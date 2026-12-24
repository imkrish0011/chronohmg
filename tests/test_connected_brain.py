"""Brutal Phase 1 test suite for the ChronoHMG v0.4.0 Connected Brain (``chronohmgd``).

Covers git auto-scoping, low-RAM activity tracking, token-exhaustion cross-agent
handoffs over live HTTP + MCP + disk mirror, secret blocking, corrupt-config
preservation, Windows PATH resolution, Codex TOML idempotency, hooks resilience,
cross-platform user services, doctor diagnostics, hardened ``/ui``, and cold
compaction verification. All filesystem operations stay strictly inside ``tmp_path``.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from chronohmg import MemoryOS
from chronohmg.config import ChronoConfig
from chronohmg.daemon import DaemonConfig, MCPServer, create_http_server
from chronohmg.daemon.cli import build_ide_configs
from chronohmg.daemon.cli import main as daemon_main
from chronohmg.daemon.clients import (
    CODEX_BLOCK_END,
    CODEX_BLOCK_START,
    build_all_ide_configs,
    connect_clients,
    merge_codex_toml,
    resolve_mcp_command,
)
from chronohmg.daemon.doctor import format_doctor_report, run_doctor
from chronohmg.daemon.hooks import handle_post_commit, handle_session_start, handle_stop
from chronohmg.daemon.scope import MAX_REPO_SLUG_LEN, detect_repo_root, detect_repo_scope, sanitize_scope
from chronohmg.daemon.service import install_service, service_status, uninstall_service
from chronohmg.daemon.sync import MANAGED_END, MANAGED_START, sync_repo_files
from chronohmg.daemon.tracker import AgentActivityTracker, db_footprint, derive_checkpoint_path
from chronohmg.models import CandidateDraft, SecretDetectedError

FAKE_OPENAI_KEY = "sk-" + "1234567890abcdefghijklmnop"
FAKE_GITHUB_PAT = "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_req(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
    token: str | None = None,
) -> tuple[int, dict, dict[str, str]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers: dict[str, str] = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    if token:
        req_headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw), {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw), {k.lower(): v for k, v in exc.headers.items()}


def _http_get_raw(url: str) -> tuple[int, str, dict[str, str]]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        return (
            resp.status,
            resp.read().decode("utf-8"),
            {k.lower(): v for k, v in resp.headers.items()},
        )


def _wait_for_health(base_url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            code, payload, _ = _http_req(f"{base_url}/health")
            if code == 200 and payload.get("ok") is True:
                return
        except Exception as exc:  # pragma: no cover - startup poll loop
            last_err = exc
        time.sleep(0.1)
    raise AssertionError(f"daemon at {base_url} did not become healthy within {timeout}s: {last_err}")


def _make_git_repo(repo_dir: Path, *, origin_url: str | None = None, worktree_file: bool = False) -> Path:
    repo_dir.mkdir(parents=True, exist_ok=True)
    if worktree_file:
        (repo_dir / ".git").write_text("gitdir: ../.bare/worktrees/feature-wt\n", encoding="utf-8")
        return repo_dir
    git_dir = repo_dir / ".git"
    git_dir.mkdir(parents=True, exist_ok=True)
    if origin_url is not None:
        cfg = f'[core]\n\trepositoryformatversion = 0\n[remote "origin"]\n\turl = {origin_url}\n'
        (git_dir / "config").write_text(cfg, encoding="utf-8")
    return repo_dir


def _run_mcp_stdio_calls(mcp: MCPServer, tool_calls: list[tuple[int, str, dict]]) -> dict[int, dict]:
    msgs = [
        {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": name, "arguments": args}}
        for req_id, name, args in tool_calls
    ]
    out = io.StringIO()
    mcp.serve_stdio(inp=io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\n"), out=out)
    resps = [json.loads(line) for line in out.getvalue().strip().splitlines()]
    return {r["id"]: r for r in resps}


# ---------------------------------------------------------------------------
# 1. Git Auto-Scoping (scope.py)
# ---------------------------------------------------------------------------


def test_scope_detection_and_sanitization(tmp_path: Path):
    # HTTPS origin (nested subdirectory must walk up to root)
    https_repo = _make_git_repo(tmp_path / "r_https", origin_url="https://github.com/AcmeOrg/Billing-API.git")
    nested = https_repo / "src" / "payments"
    nested.mkdir(parents=True)
    assert detect_repo_root(nested) == https_repo.resolve()
    assert detect_repo_scope(nested) == "repo:billing-api"

    # SSH SCP-style origin
    ssh_repo = _make_git_repo(tmp_path / "r_ssh", origin_url="git@github.com:org/Cool_Repo.git")
    assert detect_repo_scope(ssh_repo) == "repo:cool_repo"

    # SSH URL scheme
    ssh_url_repo = _make_git_repo(tmp_path / "r_ssh_url", origin_url="ssh://git@gitlab.example.com/team/edge-app.git")
    assert detect_repo_scope(ssh_url_repo) == "repo:edge-app"

    # .git file (worktree/submodule) falls back cleanly to directory name
    wt_repo = _make_git_repo(tmp_path / "my-worktree-alpha", worktree_file=True)
    assert detect_repo_root(wt_repo) == wt_repo.resolve()
    assert detect_repo_scope(wt_repo) == "repo:my-worktree-alpha"

    # No .git falls back to default ("global" or custom)
    plain_dir = tmp_path / "plain_folder"
    plain_dir.mkdir()
    assert detect_repo_root(plain_dir) is None
    assert detect_repo_scope(plain_dir) == "global"
    assert detect_repo_scope(plain_dir, default="personal") == "personal"

    # Sanitization strips dangerous characters, traversal, control chars, and enforces slug cap
    assert sanitize_scope("personal") == "personal"
    assert sanitize_scope("work") == "work"
    assert sanitize_scope("global") == "global"
    assert sanitize_scope("repo:../Evil\x00Repo;rm -rf/") == "repo:evilrepo-rm--rf"
    assert sanitize_scope("repo:" + "a" * 90) == f"repo:{'a' * MAX_REPO_SLUG_LEN}"
    assert sanitize_scope("   \x1b\n  ") == "global"
    assert sanitize_scope("repo:../../../") == "global"
    assert sanitize_scope("..\\secret\\path") not in ("", "..\\secret\\path")
    assert "\\" not in sanitize_scope("..\\secret\\path")
    assert ".." not in sanitize_scope("..\\secret\\path")


# ---------------------------------------------------------------------------
# 2. Tracker & Low-RAM Bound (tracker.py)
# ---------------------------------------------------------------------------


def test_tracker_ring_buffer_concurrency_redaction_and_footprint(tmp_path: Path):
    db_file = tmp_path / "brain.db"
    cp_file = derive_checkpoint_path(db_file)
    assert cp_file == tmp_path / "checkpoints.json"
    assert derive_checkpoint_path(tmp_path / "custom.db") == tmp_path / "custom.checkpoints.json"
    assert derive_checkpoint_path(":memory:") is None

    tracker = AgentActivityTracker(max_events=200, checkpoint_path=cp_file)
    agents = ("codex", "claude-code", "opencode", "antigravity", "cursor")
    per_agent = 400

    def _spam(agent_id: str) -> None:
        for i in range(per_agent):
            op = "ingest" if i % 2 == 0 else "recall"
            tracker.record(
                agent_id=agent_id,
                op=op,
                scope="repo:stress",
                summary=f"{agent_id} step {i} " + ("x" * 260),
                tokens_used=10 if op == "recall" else 0,
                bypassed=(op == "recall" and i % 4 == 1),
                latency_ms=1.25,
                ok=True,
            )

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(_spam, agents))

    # Ring buffer strictly capped at max_events=200
    events = tracker.recent_events(limit=5000)
    assert len(events) == 200
    assert all(len(ev["summary"]) <= 160 for ev in events)

    # Per-agent counts accurate across all 2,000 concurrent writes
    listed = {a["agent_id"]: a for a in tracker.list_agents()}
    assert set(listed.keys()) == set(agents)
    total_ops = 0
    for name in agents:
        row = listed[name]
        assert row["ingest_count"] == per_agent // 2
        assert row["recall_count"] == per_agent // 2
        assert row["bypass_count"] == per_agent // 4
        assert row["tokens_used"] == (per_agent // 2) * 10
        total_ops += row["ingest_count"] + row["recall_count"]
    assert total_ops == 2000

    # Secret strings redacted in event summaries and blocked before checkpoint persistence
    ev_sec = tracker.record(
        agent_id="codex",
        op="ingest",
        scope="repo:stress",
        summary=f"leaked {FAKE_OPENAI_KEY} and {FAKE_GITHUB_PAT}",
    )
    assert FAKE_OPENAI_KEY not in ev_sec["summary"]
    assert FAKE_GITHUB_PAT not in ev_sec["summary"]
    assert "REDACTED" in ev_sec["summary"]

    with pytest.raises(SecretDetectedError) as exc_info:
        tracker.save_checkpoint(
            scope="repo:stress",
            agent_id="codex",
            task=f"Use key {FAKE_OPENAI_KEY}",
            summary="bad",
        )
    assert "openai_key" in exc_info.value.rules
    assert not cp_file.exists()

    # Valid checkpoint persists cleanly and db_footprint measures real bytes
    tracker.save_checkpoint(
        scope="repo:stress",
        agent_id="codex",
        task="Valid task",
        summary="Clean checkpoint summary.",
        next_steps=["Run tests"],
        files_touched=["app.py"],
    )
    assert cp_file.exists()
    with MemoryOS(db_path=str(db_file), cold_log=str(tmp_path / "archive.jsonl")) as mem:
        mem.ingest("CI uses pytest.", turn_id="t1", scope="repo:stress")
        fp = db_footprint(db_file, tmp_path / "archive.jsonl", cp_file)
    assert fp["db_bytes"] > 0
    assert fp["checkpoint_bytes"] > 0
    assert fp["total_bytes"] == fp["db_bytes"] + fp["wal_bytes"] + fp["cold_bytes"] + fp["checkpoint_bytes"]


# ---------------------------------------------------------------------------
# 3. Brutal Token-Exhaustion Handoff E2E (Subprocess HTTP + MCP + Disk Mirror)
# ---------------------------------------------------------------------------


def test_brutal_token_exhaustion_handoff_e2e(tmp_path: Path):
    db_path = tmp_path / "brain.db"
    cold_log = tmp_path / "archive.jsonl"
    repo_dir = _make_git_repo(tmp_path / "billing", origin_url="https://github.com/acme/billing.git")
    assert detect_repo_scope(repo_dir) == "repo:billing"

    # Seed user-owned prose outside managed markers in AGENTS.md
    user_header = "# My Team Instructions\n\nAlways keep PR descriptions concise.\n"
    user_footer = "\n## Custom Footer\nDo not delete this section.\n"
    (repo_dir / "AGENTS.md").write_text(
        f"{user_header}\n{MANAGED_START}\nold placeholder\n{MANAGED_END}\n{user_footer}",
        encoding="utf-8",
    )

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "chronohmg.daemon.cli",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--db",
            str(db_path),
            "--cold-log",
            str(cold_log),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(os.environ),
    )
    try:
        _wait_for_health(base_url, timeout=10.0)
        tok = (tmp_path / "daemon.token").read_text(encoding="utf-8").strip()

        # --- Agent 1: codex ingests rules (capped to inferred until corroborated) + saves handoff checkpoint ---
        code, ing_lint, _ = _http_req(
            f"{base_url}/v1/ingest",
            method="POST",
            body={
                "text": "We use ruff instead of flake8 in CI.",
                "turn_id": "codex-1",
                "scope": "repo:billing",
                "agent_id": "codex",
            },
            token=tok,
        )
        assert code == 200
        lint_mem_id = ing_lint["actions"][0]["mem_id"]
        _http_req(
            f"{base_url}/v1/feedback",
            method="POST",
            body={"mem_id": lint_mem_id, "direction": "+", "weight": 2.0},
            token=tok,
        )

        code, ing_jwt, _ = _http_req(
            f"{base_url}/v1/ingest",
            method="POST",
            body={
                "text": "Use JWT auth on API routes.",
                "turn_id": "codex-2",
                "scope": "repo:billing",
                "agent_id": "codex",
            },
            token=tok,
        )
        assert code == 200
        jwt_mem_id = ing_jwt["actions"][0]["mem_id"]
        _http_req(
            f"{base_url}/v1/feedback",
            method="POST",
            body={"mem_id": jwt_mem_id, "direction": "+", "weight": 2.0},
            token=tok,
        )

        code, ho_codex, _ = _http_req(
            f"{base_url}/v1/handoff",
            method="POST",
            body={
                "task": "Auth migration",
                "summary": "Configured JWT auth on API routes; CI currently uses ruff.",
                "files_touched": ["auth.py"],
                "next_steps": ["Add refresh token test"],
                "scope": "repo:billing",
                "agent_id": "codex",
            },
            token=tok,
        )
        assert code == 200 and ho_codex["ok"] is True

        # --- Agent 2: claude-code resumes via MCP (zero copy-paste!), updates ruff -> biome, saves new checkpoint ---
        claude_mcp = MCPServer(daemon_url=base_url, auth_token=tok, default_scope="repo:billing", agent_id="claude-code")
        res_claude = _run_mcp_stdio_calls(
            claude_mcp,
            [(1, "memory_handoff_resume", {"scope": "repo:billing", "budget": 480, "next_agent": "claude-code"})],
        )
        resume_text = res_claude[1]["result"]["content"][0]["text"]
        assert res_claude[1]["result"]["isError"] is False
        assert "Auth migration" in resume_text
        assert "auth.py" in resume_text
        assert "Add refresh token test" in resume_text
        assert "ruff" in resume_text
        assert "JWT" in resume_text

        # Replace ruff rule with biome decision cleanly
        code, rep_res, _ = _http_req(
            f"{base_url}/v1/replace",
            method="POST",
            body={
                "slot_or_id": lint_mem_id,
                "new_text": "We use biome instead of ruff for CI linting.",
                "turn_id": "claude-1",
                "scope": "repo:billing",
                "agent_id": "claude-code",
            },
            token=tok,
        )
        assert code == 200 and rep_res["status"] == "replaced"

        # Save new checkpoint from claude-code
        save_claude = _run_mcp_stdio_calls(
            claude_mcp,
            [
                (
                    2,
                    "memory_handoff_save",
                    {
                        "task": "Auth migration - lint switched to biome",
                        "summary": "Replaced ruff with biome in CI; JWT auth remains active.",
                        "files_touched": ["auth.py", "biome.json"],
                        "next_steps": ["Add refresh token expiry test"],
                        "scope": "repo:billing",
                        "agent_id": "claude-code",
                    },
                )
            ],
        )
        assert save_claude[2]["result"]["isError"] is False

        # --- Agent 3: opencode resumes via MCP -> sees claude-code's latest checkpoint, NOT stale ruff rule ---
        opencode_mcp = MCPServer(daemon_url=base_url, auth_token=tok, default_scope="repo:billing", agent_id="opencode")
        res_oc = _run_mcp_stdio_calls(
            opencode_mcp,
            [(1, "memory_handoff_resume", {"scope": "repo:billing", "budget": 480, "next_agent": "opencode"})],
        )
        assert res_oc[1]["result"]["isError"] is False
        oc_text = res_oc[1]["result"]["content"][0]["text"]
        assert "Auth migration - lint switched to biome" in oc_text
        assert "Previous agent: claude-code" in oc_text
        assert "biome.json" in oc_text
        assert "We use ruff instead of flake8 in CI." not in oc_text

        # --- Agent 4: antigravity recalls updated decision within budget + CNE 0-token bypass ---
        ag_mcp = MCPServer(daemon_url=base_url, auth_token=tok, default_scope="repo:billing", agent_id="antigravity")
        res_ag = _run_mcp_stdio_calls(
            ag_mcp,
            [
                (1, "memory_recall", {"query": "What CI linter do we use?", "scope": "repo:billing", "budget": 300}),
                (2, "memory_recall", {"query": "What is 2 + 2?", "scope": "repo:billing"}),
            ],
        )
        assert res_ag[1]["result"]["isError"] is False
        assert "biome" in res_ag[1]["result"]["content"][0]["text"].lower()
        assert res_ag[2]["result"]["isError"] is False
        bypass_payload = json.loads(res_ag[2]["result"]["content"][0]["text"])
        assert bypass_payload["bypassed"] is True and bypass_payload["tokens_used"] == 0

        # --- Agent 5: cursor reads synced AGENTS.md + .cursor/rules/chronohmg.mdc ---
        code, sync1, _ = _http_req(
            f"{base_url}/v1/sync",
            method="POST",
            body={"repo_dir": str(repo_dir), "scope": "repo:billing", "budget": 480, "agent_id": "cursor"},
            token=tok,
        )
        assert code == 200 and sync1["ok"] is True
        agents_md_1 = (repo_dir / "AGENTS.md").read_text(encoding="utf-8")
        mdc_1 = (repo_dir / ".cursor" / "rules" / "chronohmg.mdc").read_text(encoding="utf-8")

        assert user_header in agents_md_1
        assert user_footer in agents_md_1
        assert MANAGED_START in agents_md_1 and MANAGED_END in agents_md_1
        assert "Auth migration - lint switched to biome" in agents_md_1
        assert "biome" in agents_md_1.lower()
        assert "alwaysApply: true" in mdc_1
        assert "Auth migration - lint switched to biome" in mdc_1

        # Strictly idempotent second sync
        code, sync2, _ = _http_req(
            f"{base_url}/v1/sync",
            method="POST",
            body={"repo_dir": str(repo_dir), "scope": "repo:billing", "budget": 480, "agent_id": "cursor"},
            token=tok,
        )
        assert code == 200 and sync2["ok"] is True
        assert sync2["files"]["AGENTS.md"]["status"] == "unchanged"
        assert sync2["files"]["cursor_rule"]["status"] == "unchanged"
        assert (repo_dir / "AGENTS.md").read_text(encoding="utf-8") == agents_md_1
        assert (repo_dir / ".cursor" / "rules" / "chronohmg.mdc").read_text(encoding="utf-8") == mdc_1

        # --- Verify /v1/agents reports all participating agents with real counts & timestamps ---
        code, agents_resp, _ = _http_req(f"{base_url}/v1/agents", token=tok)
        assert code == 200
        by_agent = {a["agent_id"]: a for a in agents_resp["agents"]}
        for expected_agent in ("codex", "claude-code", "opencode", "antigravity"):
            assert expected_agent in by_agent, f"missing {expected_agent} in {list(by_agent)}"
            assert by_agent[expected_agent]["last_seen_iso"].endswith("Z")
        assert by_agent["codex"]["ingest_count"] >= 2
        assert by_agent["codex"]["handoff_saves"] >= 1
        assert by_agent["claude-code"]["handoff_resumes"] >= 1
        assert by_agent["claude-code"]["handoff_saves"] >= 1
        assert by_agent["opencode"]["handoff_resumes"] >= 1
        assert by_agent["antigravity"]["recall_count"] >= 2
        assert by_agent["antigravity"]["bypass_count"] >= 1
        assert agents_resp["footprint"]["db_bytes"] > 0

        # --- Cross-repo isolation: repo:other MUST NOT see repo:billing checkpoint or facts ---
        code, ho_other, _ = _http_req(f"{base_url}/v1/handoff?scope=repo:other&next_agent=verifier", token=tok)
        assert code == 200
        assert ho_other["checkpoint"] is None
        assert "Auth migration" not in ho_other["prompt"]
        assert "biome" not in ho_other["prompt"].lower()
        assert "JWT" not in ho_other["prompt"]

        code, rec_other, _ = _http_req(
            f"{base_url}/v1/recall",
            method="POST",
            body={"query": "What CI linter and auth do we use?", "scope": "repo:other", "force_retrieve": True},
            token=tok,
        )
        assert code == 200
        assert "biome" not in rec_other["context"].lower()
        assert "JWT" not in rec_other["context"]

        # Verify /v1/stats additive keys
        code, stats, _ = _http_req(f"{base_url}/v1/stats", token=tok)
        assert code == 200
        assert stats["connected_agents_count"] >= 4
        assert stats["footprint"]["total_bytes"] > 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)


# ---------------------------------------------------------------------------
# 4. Security & Robustness
# ---------------------------------------------------------------------------


def test_secrets_blocked_across_http_mcp_hooks_and_sync(tmp_path: Path):
    db_path = tmp_path / "brain.db"
    repo_dir = _make_git_repo(tmp_path / "sec_repo", origin_url="https://github.com/acme/sec-repo.git")
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(db_path))
    server, runtime = create_http_server(cfg)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = cfg.base_url
    try:
        # POST /v1/handoff blocks OpenAI & GitHub PATs without echoing raw secrets
        for label, key in (("openai_key", FAKE_OPENAI_KEY), ("github_pat", FAKE_GITHUB_PAT)):
            code, resp, _ = _http_req(
                f"{base}/v1/handoff",
                method="POST",
                body={
                    "task": "Config update",
                    "summary": f"Token is {key}",
                    "scope": "repo:sec-repo",
                    "agent_id": "codex",
                },
                token=runtime.auth_token,
            )
            assert code == 400 and resp["error"] == "secret_blocked"
            assert label in resp["rules"]
            assert key not in json.dumps(resp)

        # MCP memory_handoff_save blocks secrets cleanly
        mcp = MCPServer(daemon_url=base, auth_token=runtime.auth_token, default_scope="repo:sec-repo", agent_id="claude-code")
        mcp_out = _run_mcp_stdio_calls(
            mcp,
            [
                (
                    1,
                    "memory_handoff_save",
                    {
                        "task": "Save env",
                        "summary": f"GH token {FAKE_GITHUB_PAT}",
                        "next_steps": [f"export OPENAI_API_KEY={FAKE_OPENAI_KEY}"],
                    },
                )
            ],
        )
        assert mcp_out[1]["result"]["isError"] is True
        raw_mcp = json.dumps(mcp_out[1])
        assert "secret_blocked" in raw_mcp
        assert FAKE_GITHUB_PAT not in raw_mcp
        assert FAKE_OPENAI_KEY not in raw_mcp

        # hooks.handle_stop blocks secret lines cleanly
        stop_res = handle_stop(
            daemon_url=base,
            db_path=str(db_path),
            payload_text=json.dumps(
                {"last_assistant_message": f"Rule: always pass {FAKE_OPENAI_KEY} and {FAKE_GITHUB_PAT}"}
            ),
            cwd=str(repo_dir),
        )
        assert stop_res["ok"] is True
        assert stop_res["ingested"] == 0
        assert stop_res["skipped_secrets"] >= 1

        # Defense-in-depth: sync_repo_files never writes secrets even if injected into a fake tracker
        class _LeakyTracker:
            def build_handoff_packet(self, _mem, _scope, budget=480, next_agent="coding-agent"):
                return {
                    "prompt": "\n".join(
                        [
                            "# Handoff",
                            f"Leak1: {FAKE_OPENAI_KEY}",
                            f"Leak2: {FAKE_GITHUB_PAT}",
                            "Safe rule: run pytest before push.",
                        ]
                    )
                }

        sync_out = sync_repo_files(
            runtime.mem,
            tracker=_LeakyTracker(),
            repo_dir=repo_dir,
            scope="repo:sec-repo",
            budget=480,
        )
        assert sync_out["ok"] is True
        assert "openai_key" in sync_out["blocked_rules"]
        assert "github_pat" in sync_out["blocked_rules"]

        # Verify zero secret leakage in AGENTS.md, .mdc, checkpoints.json, and /v1/events
        agents_txt = (repo_dir / "AGENTS.md").read_text(encoding="utf-8")
        mdc_txt = (repo_dir / ".cursor" / "rules" / "chronohmg.mdc").read_text(encoding="utf-8")
        assert "Safe rule: run pytest before push." in agents_txt
        cp_path = derive_checkpoint_path(db_path)
        cp_txt = cp_path.read_text(encoding="utf-8") if cp_path and cp_path.exists() else ""
        _, ev_resp, _ = _http_req(f"{base}/v1/events?limit=50")
        ev_txt = json.dumps(ev_resp)
        for blob in (agents_txt, mdc_txt, cp_txt, ev_txt):
            assert FAKE_OPENAI_KEY not in blob
            assert FAKE_GITHUB_PAT not in blob
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()


def test_clients_corrupt_json_backups_windows_path_and_codex_toml(tmp_path: Path):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    repo_dir = _make_git_repo(tmp_path / "repo", origin_url="https://github.com/acme/demo.git")
    db_file = tmp_path / "brain.db"
    url = "http://127.0.0.1:7437"

    # Pre-seed unrelated keys in Cursor & Claude Code settings, and corrupt Antigravity JSON
    cursor_cfg = fake_home / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    orig_cursor = json.dumps({"mcpServers": {"other-tool": {"command": "node", "args": ["srv.js"]}}, "theme": "dark"})
    cursor_cfg.write_text(orig_cursor, encoding="utf-8")

    claude_settings = fake_home / ".claude" / "settings.json"
    claude_settings.parent.mkdir(parents=True)
    orig_hooks = json.dumps(
        {
            "permissions": {"allow": ["Bash(git status)"]},
            "hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": "echo existing"}]}]},
        }
    )
    claude_settings.write_text(orig_hooks, encoding="utf-8")

    ag_cfg = fake_home / ".gemini" / "antigravity" / "mcp_config.json"
    ag_cfg.parent.mkdir(parents=True)
    corrupt_raw = "{not valid json!!!"
    ag_cfg.write_text(corrupt_raw, encoding="utf-8")

    codex_cfg = fake_home / ".codex" / "config.toml"
    codex_cfg.parent.mkdir(parents=True)
    codex_cfg.write_text('model = "gpt-5-codex"\n', encoding="utf-8")

    res = connect_clients(
        daemon_url=url,
        db_path=str(db_file),
        repo_dir=repo_dir,
        home=fake_home,
        probe_mcp=False,
    )
    # Corrupt JSON causes ok=False and leaves corrupt file untouched
    assert res["ok"] is False
    assert res["clients"]["antigravity"]["status"] == "error_corrupt_json"
    assert ag_cfg.read_text(encoding="utf-8") == corrupt_raw

    # Unrelated keys preserved + .chronohmg.bak created
    cursor_bak = cursor_cfg.with_name("mcp.json.chronohmg.bak")
    assert cursor_bak.exists() and cursor_bak.read_text(encoding="utf-8") == orig_cursor
    cursor_data = json.loads(cursor_cfg.read_text(encoding="utf-8"))
    assert cursor_data["theme"] == "dark"
    assert cursor_data["mcpServers"]["other-tool"]["command"] == "node"
    assert cursor_data["mcpServers"]["chronohmg"]["command"] == sys.executable
    assert "chronohmg.daemon.cli" in cursor_data["mcpServers"]["chronohmg"]["args"]
    assert "chronohmgd" not in cursor_data["mcpServers"]["chronohmg"]["command"]

    hooks_bak = claude_settings.with_name("settings.json.chronohmg.bak")
    assert hooks_bak.exists() and hooks_bak.read_text(encoding="utf-8") == orig_hooks
    hooks_data = json.loads(claude_settings.read_text(encoding="utf-8"))
    assert hooks_data["permissions"] == {"allow": ["Bash(git status)"]}
    assert any("echo existing" in json.dumps(g) for g in hooks_data["hooks"]["SessionStart"])
    assert any("chronohmg.daemon.cli" in json.dumps(g) for g in hooks_data["hooks"]["SessionStart"])
    assert any("chronohmg.daemon.cli" in json.dumps(g) for g in hooks_data["hooks"]["Stop"])

    # Windows PATH fix across resolve_mcp_command / build_all_ide_configs / build_ide_configs
    cmd = resolve_mcp_command(url, str(db_file), agent_id="cursor")
    assert cmd[0] == sys.executable
    assert cmd[1:3] == ["-m", "chronohmg.daemon.cli"]
    all_cfgs = build_all_ide_configs(url, str(db_file))
    compat_cfgs = build_ide_configs(url, db_path=str(db_file))
    assert set(all_cfgs.keys()) == {"claude_code", "claude_desktop", "cursor", "opencode", "antigravity", "codex"}
    assert set(compat_cfgs.keys()) == set(all_cfgs.keys())
    for key in ("claude_code", "claude_desktop", "cursor", "antigravity"):
        assert all_cfgs[key]["mcpServers"]["chronohmg"]["command"] == sys.executable
        assert "chronohmg.daemon.cli" in all_cfgs[key]["mcpServers"]["chronohmg"]["args"]
    assert all_cfgs["opencode"]["mcp"]["chronohmg"]["command"][0] == sys.executable
    assert "chronohmg.daemon.cli" in all_cfgs["opencode"]["mcp"]["chronohmg"]["command"]
    assert CODEX_BLOCK_START in all_cfgs["codex"] and CODEX_BLOCK_END in all_cfgs["codex"]
    assert "chronohmg.daemon.cli" in all_cfgs["codex"]

    # Codex TOML merge is strictly idempotent and preserves surrounding TOML keys
    toml_once = codex_cfg.read_text(encoding="utf-8")
    assert 'model = "gpt-5-codex"' in toml_once
    assert toml_once.count(CODEX_BLOCK_START) == 1
    assert toml_once.count(CODEX_BLOCK_END) == 1
    toml_twice = merge_codex_toml(toml_once, all_cfgs["codex"])
    assert toml_twice == toml_once
    assert toml_twice.count(CODEX_BLOCK_START) == 1


def test_hooks_offline_and_garbage_stdin_exit_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    dead_url = f"http://127.0.0.1:{_free_port()}"
    missing_db = str(tmp_path / "does_not_exist.db")
    plain = tmp_path / "plain"
    plain.mkdir()

    # Offline daemon + missing DB: direct handlers return safely without raising
    assert handle_session_start(daemon_url=dead_url, db_path=missing_db, cwd=str(plain), timeout=0.2) == ""
    stop_out = handle_stop(
        daemon_url=dead_url,
        db_path=missing_db,
        payload_text="{garbage json!!!",
        cwd=str(plain),
        timeout=0.2,
    )
    assert stop_out["ok"] is True and stop_out["ingested"] == 0
    pc_out = handle_post_commit(daemon_url=dead_url, db_path=missing_db, repo_dir=str(plain), timeout=0.2)
    assert pc_out["ok"] is True and pc_out["status"] == "not_a_git_repo"

    # CLI hook subcommands always exit 0 cleanly even with garbage stdin and offline daemon
    monkeypatch.setattr(sys, "stdin", io.StringIO("{corrupt stdin payload"))
    assert (
        daemon_main(["hook", "stop", "--url", dead_url, "--db", missing_db, "--cwd", str(plain)]) == 0
    )
    assert (
        daemon_main(["hook", "session-start", "--url", dead_url, "--db", missing_db, "--cwd", str(plain)]) == 0
    )
    assert (
        daemon_main(["hook", "post-commit", "--url", dead_url, "--db", missing_db, "--cwd", str(plain)]) == 0
    )


@pytest.mark.parametrize("plat", ["windows", "macos", "linux"])
def test_service_dry_run_and_temp_lifecycle_all_platforms(tmp_path: Path, plat: str):
    fake_home = tmp_path / f"home_{plat}"
    fake_appdata = fake_home / "AppData" / "Roaming"
    db_path = str(fake_home / ".chronohmg" / "brain.db")

    dry = install_service(
        daemon_url="http://127.0.0.1:7437",
        db_path=db_path,
        home=fake_home,
        platform_name=plat,
        appdata=str(fake_appdata),
        dry_run=True,
    )
    assert dry["ok"] is True and dry["status"] == "dry_run"
    svc_path = Path(dry["path"])
    assert not svc_path.exists()
    assert str(fake_home) in str(svc_path)
    assert "chronohmg.daemon.cli" in dry["content"]

    inst = install_service(
        daemon_url="http://127.0.0.1:7437",
        db_path=db_path,
        home=fake_home,
        platform_name=plat,
        appdata=str(fake_appdata),
        dry_run=False,
    )
    assert inst["ok"] is True and inst["status"] == "installed"
    assert svc_path.exists()

    st = service_status(
        home=fake_home,
        platform_name=plat,
        appdata=str(fake_appdata),
        daemon_url=f"http://127.0.0.1:{_free_port()}",
    )
    assert st["ok"] is True and st["installed"] is True and st["daemon_alive"] is False

    rem = uninstall_service(home=fake_home, platform_name=plat, appdata=str(fake_appdata))
    assert rem["ok"] is True and rem["status"] == "removed"
    assert not svc_path.exists()

    rem2 = uninstall_service(home=fake_home, platform_name=plat, appdata=str(fake_appdata))
    assert rem2["ok"] is True and rem2["status"] == "not_installed"


def test_doctor_structured_checks_detects_missing_and_corrupt(tmp_path: Path):
    fake_home = tmp_path / "doc_home"
    fake_home.mkdir()
    db_file = tmp_path / "brain.db"
    with MemoryOS(db_path=str(db_file)) as mem:
        mem.ingest("Use pytest.", turn_id="t1", scope="repo:doc")

    # Missing IDE configs -> ok=True with warnings
    rep_missing = run_doctor(
        daemon_url=f"http://127.0.0.1:{_free_port()}",
        db_path=str(db_file),
        home=fake_home,
        probe_mcp=False,
    )
    assert rep_missing["ok"] is True
    assert rep_missing["warnings"] > 0
    assert rep_missing["failures"] == 0
    by_id = {c["id"]: c for c in rep_missing["checks"]}
    assert by_id["python"]["status"] == "ok"
    assert by_id["sqlite_wal"]["status"] == "ok"
    assert by_id["cold_archive"]["status"] == "ok"
    assert by_id["client:cursor"]["status"] == "warn"
    rendered = format_doctor_report(rep_missing, use_color=False)
    assert "ChronoHMG Doctor" in rendered and "Summary:" in rendered

    # Corrupt JSON config -> ok=False with failure reported cleanly
    cursor_cfg = fake_home / ".cursor" / "mcp.json"
    cursor_cfg.parent.mkdir(parents=True)
    cursor_cfg.write_text("{broken", encoding="utf-8")
    rep_corrupt = run_doctor(
        daemon_url=f"http://127.0.0.1:{_free_port()}",
        db_path=str(db_file),
        home=fake_home,
        probe_mcp=False,
    )
    assert rep_corrupt["ok"] is False
    assert rep_corrupt["failures"] >= 1
    corrupt_by_id = {c["id"]: c for c in rep_corrupt["checks"]}
    assert corrupt_by_id["client:cursor"]["status"] == "fail"


def test_web_ui_headers_no_cdn_and_no_innerhtml_xss():
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=":memory:")
    server, runtime = create_http_server(cfg)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        for route in ("/ui", "/"):
            status, html, headers = _http_get_raw(f"{cfg.base_url}{route}")
            assert status == 200
            assert "text/html" in headers.get("content-type", "")
            assert headers.get("x-content-type-options") == "nosniff"
            csp = headers.get("content-security-policy", "")
            assert "default-src 'self'" in csp
            assert "connect-src 'self'" in csp
            assert "frame-ancestors 'none'" in csp

            lowered = html.lower()
            for banned_cdn in ("fonts.googleapis", "cdn.", "unpkg.", "jsdelivr", "cloudflare", "cdnjs"):
                assert banned_cdn not in lowered, f"found external CDN reference {banned_cdn!r} on {route}"
            assert not re.search(r"""<(?:script|link|img)[^>]+(?:src|href)=["']https?://""", html, re.IGNORECASE)
            assert "innerhtml" not in lowered, f"unsafe innerHTML found in {route} HTML"
            assert "outerhtml" not in lowered, f"unsafe outerHTML found in {route} HTML"
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()


# ---------------------------------------------------------------------------
# 5. Low-Memory Compaction Proof
# ---------------------------------------------------------------------------


def test_low_memory_compaction_and_archive_verification(tmp_path: Path):
    db_file = tmp_path / "brain.db"
    cold_log = tmp_path / "archive.jsonl"
    chrono_cfg = ChronoConfig(delta_compact=50.0)
    with MemoryOS(db_path=str(db_file), cold_log=str(cold_log), config=chrono_cfg) as mem:
        cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(db_file), cold_log=str(cold_log))
        server, runtime = create_http_server(cfg, mem=mem)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        base = cfg.base_url
        try:
            # Ingest 600+ rolling turns across scopes & agents producing superseded historical L=0 leaves
            scopes = ("repo:alpha", "repo:beta", "personal")
            agents = ("codex", "claude-code", "opencode")
            for i in range(620):
                sc = scopes[i % len(scopes)]
                ag = agents[i % len(agents)]
                slot = f"rollout.version.{sc}"
                mem.ingest(
                    f"Deployment revision {i} for {sc} uses strategy_{i % 7}.",
                    turn_id=f"turn-{i}",
                    scope=sc,
                    agent_id=ag,
                    source_tier="explicit",
                    candidates=[
                        CandidateDraft(
                            pi=f"Deployment revision {i} for {sc} uses strategy_{i % 7}.",
                            category="Project",
                            slot_key=slot,
                            salience=0.90,
                            is_shift=(i >= len(scopes)),
                        )
                    ],
                    tau_override=float(i + 1),
                )
            # High-confidence explicit rule + active handoff checkpoint in repo:alpha
            mem.ingest(
                "Core invariant: keep API responses strictly under 100ms p95.",
                turn_id="turn-rule",
                scope="repo:alpha",
                agent_id="codex",
                source_tier="explicit",
                candidates=[
                    CandidateDraft(
                        pi="Core invariant: keep API responses strictly under 100ms p95.",
                        category="Constraint",
                        slot_key="api.latency_sla",
                        salience=0.98,
                    )
                ],
                tau_override=700.0,
            )
            mem.store.set_meta("logical_clock", "700.0")
            runtime.tracker.save_checkpoint(
                scope="repo:alpha",
                agent_id="codex",
                task="Latency optimization",
                summary="Kept p95 under 100ms after batching queries.",
                files_touched=["store.py"],
                next_steps=["Verify cold compaction"],
                logical_clock=mem.store.get_clock(),
            )

            _, stats_before, _ = _http_req(f"{base}/v1/stats", token=runtime.auth_token)
            hot_before = stats_before["hot_l0_total"]
            assert hot_before >= 600

            code, compact_res, _ = _http_req(f"{base}/v1/compact", method="POST", body={"force": True}, token=runtime.auth_token)
            assert code == 200 and compact_res["evicted"] > 400

            _, stats_after, _ = _http_req(f"{base}/v1/stats", token=runtime.auth_token)
            assert stats_after["hot_l0_total"] < hot_before * 0.25
            assert stats_after["cold_archived"] > 400
            assert stats_after["footprint"]["cold_bytes"] > 0

            code, verify_res, _ = _http_req(f"{base}/v1/verify-archive", token=runtime.auth_token)
            assert code == 200 and verify_res["ok"] is True
            assert verify_res["records"] == stats_after["cold_archived"]

            # Handoff checkpoint & high-confidence constraint remain intact post-compaction
            code, ho_after, _ = _http_req(f"{base}/v1/handoff?scope=repo:alpha&budget=480&next_agent=claude-code", token=runtime.auth_token)
            assert code == 200
            assert "Latency optimization" in ho_after["prompt"]
            assert "100ms" in ho_after["prompt"]
        finally:
            server.shutdown()
            server.server_close()
            runtime.close()
