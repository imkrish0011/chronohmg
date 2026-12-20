"""Integration tests for ``chronohmgd`` HTTP server, MCP stdio JSON-RPC server, and dashboard."""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from chronohmg import MemoryOS
from chronohmg.daemon import DaemonConfig, MCPServer, create_http_server, render_dashboard
from chronohmg.daemon.cli import build_ide_configs


def _http_req(url: str, *, method: str = "GET", body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_daemon_refuses_non_loopback_without_token():
    cfg = DaemonConfig(host="0.0.0.0", port=7437, auth_token=None)
    with pytest.raises(ValueError, match="non-loopback"):
        cfg.validate()
    DaemonConfig(host="0.0.0.0", port=7437, auth_token="secret-tok").validate()


def test_http_daemon_full_lifecycle_and_security():
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=":memory:", auth_token="tok-123", max_request_bytes=2048)
    server, runtime = create_http_server(cfg)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = cfg.base_url
    try:
        # /health is unauthenticated
        code, h = _http_req(f"{base}/health")
        assert code == 200 and h["ok"] is True

        # Protected endpoints require Bearer token
        code, _ = _http_req(f"{base}/v1/stats")
        assert code == 401
        code, _ = _http_req(f"{base}/v1/stats", token="wrong")
        assert code == 401

        # Ingest + scoped recall + CNE 0-token bypass
        code, ing1 = _http_req(
            f"{base}/v1/ingest",
            method="POST",
            body={"text": "Database is PostgreSQL 16.", "turn_id": "t1", "scope": "repo:alpha"},
            token="tok-123",
        )
        assert code == 200 and ing1["actions"][0]["status"] == "activated"
        mid = ing1["actions"][0]["mem_id"]

        code, ing2 = _http_req(
            f"{base}/v1/ingest",
            method="POST",
            body={"text": "Database is SQLite WAL.", "turn_id": "t2", "scope": "repo:beta"},
            token="tok-123",
        )
        assert code == 200

        code, rec_a = _http_req(
            f"{base}/v1/recall",
            method="POST",
            body={"query": "What database?", "scope": "repo:alpha"},
            token="tok-123",
        )
        assert code == 200 and "PostgreSQL" in rec_a["context"] and "SQLite" not in rec_a["context"]

        code, rec_gen = _http_req(
            f"{base}/v1/recall",
            method="POST",
            body={"query": "What is 2 + 2?", "scope": "repo:alpha"},
            token="tok-123",
        )
        assert code == 200 and rec_gen["bypassed"] is True and rec_gen["tokens_used"] == 0

        # Feedback + blame + timetravel
        code, fb = _http_req(
            f"{base}/v1/feedback",
            method="POST",
            body={"mem_id": mid, "direction": "+", "weight": 1.0},
            token="tok-123",
        )
        assert code == 200 and fb["confidence"] > 0.9

        code, blame = _http_req(f"{base}/v1/blame/{mid}", token="tok-123")
        assert code == 200 and blame["node"]["id"] == mid

        code, snap = _http_req(f"{base}/v1/timetravel?tau=1.0&scope=repo:alpha", token="tok-123")
        assert code == 200 and len(snap["nodes"]) == 1

        # Secret blocked without echoing raw key
        fake_key = "sk-" + "ZzYyXx112233445566778899"
        code, sec = _http_req(
            f"{base}/v1/ingest",
            method="POST",
            body={"text": f"key {fake_key}", "turn_id": "t_sec"},
            token="tok-123",
        )
        assert code == 400 and sec["error"] == "secret_blocked" and fake_key not in json.dumps(sec)

        # Oversized body rejected cleanly with 413
        code, big = _http_req(
            f"{base}/v1/ingest",
            method="POST",
            body={"text": "x" * 3000},
            token="tok-123",
        )
        assert code == 413

        # Rollback + compact + verify-archive + dashboard render
        code, rb = _http_req(
            f"{base}/v1/rollback", method="POST", body={"turn_id": "t2", "dry_run": False}, token="tok-123"
        )
        assert code == 200 and len(rb["purged"]) == 1

        code, cp = _http_req(f"{base}/v1/compact", method="POST", body={"force": True}, token="tok-123")
        assert code == 200 and "evicted" in cp

        code, va = _http_req(f"{base}/v1/verify-archive", token="tok-123")
        assert code == 200 and va["ok"] is True

        code, stats = _http_req(f"{base}/v1/stats", token="tok-123")
        assert code == 200
        frame = render_dashboard(stats, source_label=base)
        assert "CHRONOHMG KERNEL MONITOR" in frame
        assert "CNE Bypass" in frame
        assert "repo:alpha" in frame

        # MCP server proxying live daemon over HTTP
        mcp = MCPServer(daemon_url=base, auth_token="tok-123", default_scope="repo:alpha")
        init_r = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_r and init_r["result"]["serverInfo"]["name"] == "chronohmgd"
        call_r = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "memory_recall", "arguments": {"query": "What database?"}},
            }
        )
        assert call_r and call_r["result"]["isError"] is False
        assert "PostgreSQL" in call_r["result"]["content"][0]["text"]
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()


def test_mcp_stdio_embedded_protocol_and_ide_configs():
    with MemoryOS(db_path=":memory:") as mem:
        mcp = MCPServer(mem=mem, default_scope="personal")
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},  # no response expected
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "memory_ingest", "arguments": {"text": "I moved to Pune last week.", "turn_id": "t1"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "memory_recall", "arguments": {"query": "Where do I live?"}},
            },
            {"jsonrpc": "2.0", "id": 6, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "chronohmg://scopes"}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 9, "method": "no/method"},
        ]
        inp = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
        out = io.StringIO()
        mcp.serve_stdio(inp=inp, out=out)
        responses = [json.loads(line) for line in out.getvalue().strip().splitlines()]
        assert len(responses) == 9  # notification skipped!
        by_id = {r["id"]: r for r in responses}
        assert len(by_id[3]["result"]["tools"]) == 7
        assert "Pune" in by_id[5]["result"]["content"][0]["text"]
        assert len(by_id[6]["result"]["resources"]) == 2
        assert "personal" in by_id[7]["result"]["contents"][0]["text"]
        assert by_id[8]["result"]["isError"] is True
        assert by_id[9]["error"]["code"] == -32601

    cfgs = build_ide_configs("http://127.0.0.1:7437", db_path="C:/brain.db")
    assert set(cfgs.keys()) == {"claude_desktop", "cursor", "antigravity", "opencode"}
