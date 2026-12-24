"""Integration tests for ``chronohmgd`` HTTP server, MCP stdio JSON-RPC server, and dashboard."""

from __future__ import annotations

import http.client
import io
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from chronohmg import MemoryOS
from chronohmg.daemon import DaemonConfig, MCPServer, create_http_server, render_dashboard
from chronohmg.daemon.cli import build_ide_configs
from chronohmg.daemon.cli import main as daemon_main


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

        # Ingest over HTTP is capped to inferred (staged, never self-granted explicit), then corroborated via feedback
        code, ing1 = _http_req(
            f"{base}/v1/ingest",
            method="POST",
            body={"text": "Database is PostgreSQL 16.", "turn_id": "t1", "scope": "repo:alpha"},
            token="tok-123",
        )
        assert code == 200 and ing1["actions"][0]["status"] == "staged"
        assert ing1["effective_source_tier"] == "inferred"
        mid = ing1["actions"][0]["mem_id"]

        # Corroborate via feedback (+) so it crosses theta_confidence and promotes to active recall
        code, fb_prom = _http_req(
            f"{base}/v1/feedback",
            method="POST",
            body={"mem_id": mid, "direction": "+", "weight": 2.0},
            token="tok-123",
        )
        assert code == 200 and fb_prom["state"] == "active"

        code, _ing2 = _http_req(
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
            body={"mem_id": mid, "direction": "+", "weight": 2.0},
            token="tok-123",
        )
        assert code == 200 and fb["confidence"] > 0.8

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
        code, _big = _http_req(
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
        assert len(by_id[3]["result"]["tools"]) == 9
        assert "Pune" in by_id[5]["result"]["content"][0]["text"]
        assert len(by_id[6]["result"]["resources"]) == 3
        assert "personal" in by_id[7]["result"]["contents"][0]["text"]
        assert by_id[8]["result"]["isError"] is True
        assert by_id[9]["error"]["code"] == -32601

    cfgs = build_ide_configs("http://127.0.0.1:7437", db_path="C:/brain.db")
    assert set(cfgs.keys()) == {
        "claude_code",
        "claude_desktop",
        "cursor",
        "opencode",
        "antigravity",
        "codex",
    }


def test_daemon_config_cold_log_isolation_and_deferred_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Whitespace-only token must not satisfy non-loopback check.
    with pytest.raises(ValueError, match="non-loopback"):
        DaemonConfig(host="0.0.0.0", port=7437, auth_token="   ").validate()

    # Non-default DB derives a colocated archive instead of polluting ~/.chronohmg.
    custom_db = tmp_path / "brain.db"
    cfg = DaemonConfig(db_path=str(custom_db))
    assert cfg.resolved_cold_log() == str(tmp_path / "archive.jsonl")
    named_db = tmp_path / "project.db"
    assert DaemonConfig(db_path=str(named_db)).resolved_cold_log() == str(tmp_path / "project.archive.jsonl")
    assert DaemonConfig(db_path=":memory:").resolved_cold_log() is None

    # Config file with host=0.0.0.0 plus CHRONOHMGD_AUTH_TOKEN env override must succeed.
    cfg_file = tmp_path / "daemon.json"
    cfg_file.write_text(json.dumps({"host": "0.0.0.0", "port": 0, "db_path": str(custom_db)}), encoding="utf-8")
    monkeypatch.setenv("CHRONOHMGD_AUTH_TOKEN", "env-secret-tok")
    assert daemon_main(["--config", str(cfg_file), "init-config"]) == 0


def test_http_edge_cases_non_ascii_auth_keepalive_chunked_and_nan():
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=":memory:", auth_token="tok-edge", max_request_bytes=2048)
    server, runtime = create_http_server(cfg)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    host, port = "127.0.0.1", cfg.port
    try:
        # Non-ASCII Bearer token must return 401 cleanly (no TypeError disconnect).
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request("GET", "/v1/stats", headers={"Authorization": "Bearer caf\u00e9"})
        resp = conn.getresponse()
        _ = resp.read()
        conn.close()
        assert resp.status == 401

        # HTTP/1.1 keep-alive POST rejected with 401 must set Connection: close and not desync.
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request(
            "POST",
            "/v1/ingest",
            body=json.dumps({"text": "unread body"}).encode("utf-8"),
            headers={"Authorization": "Bearer wrong", "Content-Type": "application/json"},
        )
        r1 = conn.getresponse()
        _ = r1.read()
        assert r1.status == 401
        assert r1.will_close
        conn.request("GET", "/health")
        r2 = conn.getresponse()
        b2 = json.loads(r2.read().decode("utf-8"))
        conn.close()
        assert r2.status == 200 and b2["ok"] is True

        # Transfer-Encoding: chunked must be rejected explicitly rather than parsed as {}.
        conn = http.client.HTTPConnection(host, port, timeout=5)
        payload = json.dumps({"text": "chunked"}).encode("utf-8")
        conn.putrequest("POST", "/v1/ingest")
        conn.putheader("Authorization", "Bearer tok-edge")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        conn.send(f"{len(payload):x}\r\n".encode("ascii") + payload + b"\r\n0\r\n\r\n")
        rt = conn.getresponse()
        bt = json.loads(rt.read().decode("utf-8"))
        conn.close()
        assert rt.status == 400 and "Transfer-Encoding" in bt["error"]

        # NaN / Infinity must return 400 (never 500 or invalid JSON 200).
        code, ing = _http_req(
            f"{cfg.base_url}/v1/ingest",
            method="POST",
            body={"text": "Primary cache is Redis 7.", "turn_id": "t1"},
            token="tok-edge",
        )
        assert code == 200
        mid = ing["actions"][0]["mem_id"]

        conn = http.client.HTTPConnection(host, port, timeout=5)
        raw_nan = ('{"mem_id":"' + mid + '","direction":"+","weight":NaN}').encode("utf-8")
        conn.request(
            "POST",
            "/v1/feedback",
            body=raw_nan,
            headers={"Authorization": "Bearer tok-edge", "Content-Type": "application/json"},
        )
        r_nan = conn.getresponse()
        _ = r_nan.read()
        conn.close()
        assert r_nan.status == 400

        code, tt_nan = _http_req(f"{cfg.base_url}/v1/timetravel?tau=nan", token="tok-edge")
        assert code == 400 and "finite" in tt_nan["error"]

        code, _rec_bool = _http_req(
            f"{cfg.base_url}/v1/recall",
            method="POST",
            body={"query": "cache?", "budget": True},
            token="tok-edge",
        )
        assert code == 400
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()


def test_mcp_edge_cases_and_dashboard_sanitization():
    with MemoryOS(db_path=":memory:") as mem:
        mcp = MCPServer(mem=mem, default_scope="personal")
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "memory_timetravel", "arguments": {"tau": None}}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "memory_timetravel", "arguments": {"tau": float("inf")}}}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "memory_feedback", "arguments": {"mem_id": "x", "direction": "+", "weight": -1}}}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": [1, 2, 3]}),
            "123",
        ]
        out = io.StringIO()
        mcp.serve_stdio(inp=io.StringIO("\n".join(lines) + "\n"), out=out)
        resps = [json.loads(line) for line in out.getvalue().strip().splitlines()]
        assert len(resps) == 5
        assert resps[0]["result"]["isError"] is True
        assert resps[1]["result"]["isError"] is True
        assert resps[2]["result"]["isError"] is True
        assert resps[3]["error"]["code"] == -32602
        assert resps[4]["error"]["code"] == -32600

    frame = render_dashboard(
        {
            "recent_events": [
                {"tau": 1.0, "kind": "ACTIVATE", "scope": "repo:a", "summary": "hi \x1b[31mRED\x1b[0m\nBROKE"},
            ]
        },
        source_label="test",
    )
    assert "\x1b[" not in frame
    assert "hi RED BROKE" in frame
    # Every row in the bordered frame must have the exact same width.
    widths = {len(line) for line in frame.splitlines()}
    assert len(widths) == 1
