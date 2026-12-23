"""Release-hardening regression tests for Tasks 1-7."""

from __future__ import annotations

import ast
import http.client
import io
import json
import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from chronohmg.constraints import detect_constraint_semantic
from chronohmg.daemon.cli import main as daemon_cli_main
from chronohmg.daemon.config import DaemonConfig
from chronohmg.daemon.harvester import (
    _CONSTRAINT_RE,
    _scrub,
    build_session_brief,
    harvest_latest_for_repo,
    harvest_session_event,
)
from chronohmg.daemon.hooks import handle_session_start
from chronohmg.daemon.http_server import create_http_server
from chronohmg.daemon.mcp_server import MCPServer
from chronohmg.defaults import HashEmbedder, RuleExtractor
from chronohmg.mos import MemoryOS
from chronohmg.redact import scan_and_redact


def _raw_http(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection(host, port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, hdrs, data
    finally:
        conn.close()


def _write_claude_session(path: Path, *, cwd: str, messages: list[tuple[str, str]], mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        json.dumps(
            {
                "type": role,
                "sessionId": path.stem,
                "cwd": cwd,
                "message": {"role": role, "content": [{"type": "text", "text": text}]},
            }
        )
        for role, text in messages
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))


# ---------------------------------------------------------------------------
# Task 1: No backslashes inside f-string expressions (Python 3.10 / 3.11)
# ---------------------------------------------------------------------------


def test_demo_ui_has_no_backslashes_in_fstrings_and_runs_plain() -> None:
    src = Path("src/chronohmg/demo_ui.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="src/chronohmg/demo_ui.py")
    bad: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FormattedValue):
            seg = ast.get_source_segment(src, node.value) or ""
            if "\\" in seg:
                bad.append(node.lineno)
    assert not bad, f"Backslashes in f-string expressions at lines: {bad}"

    from chronohmg.demo_ui import run_demo

    buf = io.StringIO()
    with MemoryOS() as mem:
        rc = run_demo(mem, stream=buf, plain=True)
    out = buf.getvalue()
    assert rc == 0
    assert "What is 2 + 2?" in out


# ---------------------------------------------------------------------------
# Task 2: daemon CLI passes repo_cwd to MCPServer in both proxy & embedded modes
# ---------------------------------------------------------------------------


def test_daemon_cli_mcp_passes_repo_cwd_in_both_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    repo = tmp_path / "mcp_repo"
    repo.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.chdir(repo)

    captured_kwargs: list[dict[str, object]] = []

    class _FakeMCPServer:
        def __init__(self, **kwargs: object) -> None:
            captured_kwargs.append(kwargs)

        def serve_stdio(self) -> None:
            return None

    import chronohmg.daemon.cli as cli_mod

    monkeypatch.setattr(cli_mod, "MCPServer", _FakeMCPServer)
    db_file = tmp_path / "brain.db"

    # Embedded mode (--standalone)
    rc_emb = daemon_cli_main(["mcp", "--standalone", "--db", str(db_file)])
    assert rc_emb == 0
    assert captured_kwargs[-1].get("repo_cwd") is not None
    assert Path(str(captured_kwargs[-1]["repo_cwd"])).resolve() == repo.resolve()

    # Daemon proxy mode
    monkeypatch.setattr(cli_mod, "daemon_is_alive", lambda _url: True)
    rc_proxy = daemon_cli_main(["mcp", "--url", "http://127.0.0.1:7437", "--db", str(db_file)])
    assert rc_proxy == 0
    assert captured_kwargs[-1].get("repo_cwd") is not None
    assert Path(str(captured_kwargs[-1]["repo_cwd"])).resolve() == repo.resolve()


def test_mcp_resume_without_cwd_arg_picks_up_newer_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    repo = tmp_path / "mcp_fresh_repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))

    scope = f"repo:{repo.name}"
    db_file = tmp_path / "mcp_fresh.db"
    now = time.time()

    sess1 = fake_home / ".claude" / "projects" / "fresh" / "s1.jsonl"
    _write_claude_session(
        sess1,
        cwd=str(repo),
        messages=[("user", "Initial mcp task alpha")],
        mtime=now - 10,
    )

    # Embedded mode: resume with NO cwd arg harvests newer session
    with MemoryOS(db_path=str(db_file)) as mem:
        mcp_emb = MCPServer(mem=mem, default_scope=scope, repo_cwd=str(repo))
        data1, err1 = mcp_emb._call_tool(
            "memory_handoff_resume", {"scope": scope, "next_agent": "codex"}
        )
        assert not err1
        assert "Initial mcp task alpha" in data1["prompt"]

    # Daemon-proxy mode: write an even newer session, resume with NO cwd arg
    sess2 = fake_home / ".claude" / "projects" / "fresh" / "s2.jsonl"
    _write_claude_session(
        sess2,
        cwd=str(repo),
        messages=[("user", "Newer daemon mcp task beta")],
        mtime=now + 10,
    )
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(db_file))
    srv, rt = create_http_server(cfg)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        mcp_proxy = MCPServer(
            daemon_url=cfg.base_url,
            auth_token=rt.auth_token,
            default_scope=scope,
            repo_cwd=str(repo),
        )
        data2, err2 = mcp_proxy._call_tool(
            "memory_handoff_resume", {"scope": scope, "next_agent": "cursor"}
        )
        assert not err2
        assert "Newer daemon mcp task beta" in data2["prompt"]
    finally:
        srv.shutdown()
        srv.server_close()
        rt.close()


# ---------------------------------------------------------------------------
# Task 3: Refuse harvesting a repo's session under a different requested scope
# ---------------------------------------------------------------------------


def test_harvest_refuses_cross_scope_pollution_on_all_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    client_a = tmp_path / "client-a"
    (client_a / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))

    sess_a = fake_home / ".claude" / "projects" / "client-a" / "s1.jsonl"
    _write_claude_session(
        sess_a,
        cwd=str(client_a),
        messages=[("user", "Secret client-a payroll task")],
        mtime=time.time(),
    )

    db_file = tmp_path / "brain.db"
    # Direct harvest_latest_for_repo mismatch must not write under repo:client-b
    res = harvest_latest_for_repo(client_a, db_path=str(db_file), home=fake_home, scope="repo:client-b")
    assert res["saved"] is False
    assert res.get("skipped_reason") == "scope_mismatch"

    with MemoryOS(db_path=str(db_file)) as mem:
        assert mem.store.get_session_checkpoint("repo:client-b") is None
        # Manual memory under custom scope must still work!
        ing = mem.ingest("Always keep invoices in UTC.", scope="custom:finance", turn_id="t1")
        assert any(a.status == "activated" for a in ing.actions)

    # Hook path must not leak client-a into repo:client-b
    brief_hook = handle_session_start(
        daemon_url="http://127.0.0.1:1",
        db_path=str(db_file),
        cwd=str(client_a),
        scope="repo:client-b",
        agent_id="codex",
        timeout=0.2,
    )
    assert "Secret client-a payroll task" not in brief_hook

    # MCP embedded path must not leak client-a into repo:client-b
    with MemoryOS(db_path=str(db_file)) as mem:
        mcp = MCPServer(mem=mem, default_scope="repo:client-b", repo_cwd=str(client_a))
        data, is_err = mcp._call_tool("memory_handoff_resume", {"scope": "repo:client-b", "next_agent": "cursor"})
        assert not is_err
        assert "Secret client-a payroll task" not in data["prompt"]

    # HTTP GET /v1/handoff path must not leak client-a into repo:client-b
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(db_file))
    srv, rt = create_http_server(cfg)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        qs = urllib.parse.urlencode({"scope": "repo:client-b", "cwd": str(client_a)})
        st, _h, raw = _raw_http(
            "127.0.0.1",
            cfg.port,
            "GET",
            f"/v1/handoff?{qs}",
            headers={"Host": f"127.0.0.1:{cfg.port}", "Authorization": f"Bearer {rt.auth_token}"},
        )
        assert st == 200
        pkt = json.loads(raw.decode("utf-8"))
        assert "Secret client-a payroll task" not in pkt["prompt"]
    finally:
        srv.shutdown()
        srv.server_close()
        rt.close()


# ---------------------------------------------------------------------------
# Task 4: Assistant file-and-line diagnoses survive into the resume brief
# ---------------------------------------------------------------------------


def test_assistant_file_line_diagnosis_survives_into_brief(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    repo = tmp_path / "diag_repo"
    (repo / ".git").mkdir(parents=True)
    sess = fake_home / ".claude" / "projects" / "diag" / "s1.jsonl"
    _write_claude_session(
        sess,
        cwd=str(repo),
        messages=[
            ("user", "Check why login tokens expire early."),
            (
                "assistant",
                "auth.py line 88 compares expiry in local time instead of UTC. "
                "Also worker.ts:142 swallows the timeout error.",
            ),
        ],
        mtime=time.time(),
    )
    db_file = tmp_path / "diag.db"
    res = harvest_latest_for_repo(repo, db_path=str(db_file), home=fake_home)
    assert res["saved"] is True
    rcs = res["checkpoint"].get("root_causes") or []
    assert any("auth.py line 88" in r for r in rcs), f"missing diagnosis in {rcs!r}"
    assert any("worker.ts:142" in r for r in rcs), f"missing diagnosis in {rcs!r}"

    with MemoryOS(db_path=str(db_file)) as mem:
        brief = build_session_brief(mem, scope=f"repo:{repo.name}", next_agent="codex", budget=640)
        assert "auth.py line 88" in brief["prompt"]
        assert "worker.ts:142" in brief["prompt"]


# ---------------------------------------------------------------------------
# Task 5: Shared constraint detector on symptoms (and held-out eval reported separately)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Nobody should modify the schema yet.",
        "The auth folder is frozen.",
        "Do not run any migrations.",
        "Billing stays exactly as it is.",
        "Constraint: no new dependencies",
    ],
)
def test_shared_constraint_detector_catches_reported_misses(text: str) -> None:
    assert _CONSTRAINT_RE.search(text) is not None, f"harvester missed: {text!r}"
    drafts = RuleExtractor().extract(text, scope="repo:c")
    assert any(d.category == "Constraint" for d in drafts), f"extractor missed: {text!r} -> {drafts!r}"


# ---------------------------------------------------------------------------
# Task 6: Prose passwords redacted while status text stays readable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("the pwd for admin is Winter2026!", "Winter2026!"),
        ("admin's password is S3cureValue!", "S3cureValue!"),
        ("The passphrase for prod db was CorrectHorse99", "CorrectHorse99"),
        ("secret for the webhook is whsec_alpha99", "whsec_alpha99"),
        ("token for staging CI is tok_stage_42", "tok_stage_42"),
        ("db_pass = 'quoted pass 123'", "quoted pass 123"),
        ("psql --password mypgpass -U app", "mypgpass"),
    ],
)
def test_prose_and_cli_passwords_are_redacted(raw: str, secret: str) -> None:
    res = scan_and_redact(raw)
    assert secret not in res.sanitized, f"leaked in scan_and_redact: {res.sanitized!r}"
    assert secret not in _scrub(raw), f"leaked in _scrub: {_scrub(raw)!r}"


@pytest.mark.parametrize(
    "readable",
    [
        "password is required",
        "The password for admin is missing.",
        "password is invalid or expired",
        "password is stored in the vault",
    ],
)
def test_password_status_messages_stay_readable(readable: str) -> None:
    res = scan_and_redact(readable)
    assert "[REDACTED]" not in res.sanitized, f"over-redacted status text: {res.sanitized!r}"


# ---------------------------------------------------------------------------
# Task 7: Callers can write at most 'explicit', never self-grant 'confirmed'
# ---------------------------------------------------------------------------


def test_http_and_mcp_cap_caller_source_tier_at_explicit(tmp_path: Path) -> None:
    db_file = tmp_path / "tier.db"
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(db_file))
    srv, rt = create_http_server(cfg)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        tok = rt.auth_token
        # HTTP bearer caller claiming 'confirmed' is capped to 'explicit'
        st, _h, raw = _raw_http(
            "127.0.0.1",
            cfg.port,
            "POST",
            "/v1/ingest",
            headers={
                "Host": f"127.0.0.1:{cfg.port}",
                "Content-Type": "application/json",
                "Authorization": f"Bearer {tok}",
                "X-ChronoHMG-Agent": "claude-code",
            },
            body=json.dumps(
                {
                    "text": "Always run smoke_http_cap before deploy.",
                    "source_tier": "confirmed",
                    "scope": "repo:cap",
                }
            ).encode("utf-8"),
        )
        assert st == 200
        data = json.loads(raw.decode("utf-8"))
        assert data["effective_source_tier"] == "explicit"
        for act in data["actions"]:
            if act.get("mem_id"):
                node = rt.mem.store.get_node(act["mem_id"])
                assert node is not None and node.source_tier.value == "explicit"

        # MCP HTTP proxy claiming 'confirmed' is capped to 'explicit'
        mcp_http = MCPServer(daemon_url=cfg.base_url, auth_token=tok, default_scope="repo:cap")
        res_http, err_http = mcp_http._call_tool(
            "memory_ingest",
            {"text": "Always run smoke_mcp_http before deploy.", "source_tier": "confirmed"},
        )
        assert not err_http
        assert res_http["effective_source_tier"] == "explicit"
    finally:
        srv.shutdown()
        srv.server_close()
        rt.close()

    # MCP embedded mode claiming 'confirmed' is also capped to 'explicit'
    with MemoryOS(db_path=str(tmp_path / "emb.db")) as mem:
        mcp_emb = MCPServer(mem=mem, default_scope="repo:cap")
        res_emb, err_emb = mcp_emb._call_tool(
            "memory_ingest",
            {"text": "Always run smoke_mcp_emb before deploy.", "source_tier": "confirmed"},
        )
        assert not err_emb
        for act in res_emb["actions"]:
            if act.get("mem_id"):
                node = mem.store.get_node(act["mem_id"])
                assert node is not None and node.source_tier.value == "explicit"


# ---------------------------------------------------------------------------
# Follow-up release checks: MCP arg validation, varied diagnoses, semantic privacy
# ---------------------------------------------------------------------------


def test_mcp_rejects_invalid_argument_types(tmp_path: Path) -> None:
    with MemoryOS(db_path=str(tmp_path / "mcp_args.db")) as mem:
        mcp = MCPServer(mem=mem, default_scope="repo:args")
        bad_calls: list[tuple[str, dict[str, Any]]] = [
            ("memory_recall", {"query": 123}),
            ("memory_recall", {"query": "ok", "budget": "bad"}),
            ("memory_recall", {"query": "ok", "budget": True}),
            ("memory_feedback", {"mem_id": "m1", "direction": "?"}),
            ("memory_feedback", {"mem_id": "m1", "direction": "+", "weight": True}),
            ("memory_timetravel", {"tau": "nope"}),
            ("memory_rollback", {"turn_id": 42}),
            ("memory_handoff_resume", {"budget": "480"}),
        ]
        for tool_name, args in bad_calls:
            payload, is_err = mcp._call_tool(tool_name, args)
            assert is_err, f"{tool_name}({args}) should fail validation, got {payload}"
            assert "error" in payload


@pytest.mark.parametrize(
    "diagnosis",
    [
        "auth.py line 88 compares expiry in local time instead of UTC.",
        "Look at line 310 of parser.rs — it panics on empty input.",
        "On line 19 in config.yaml, timeout is set to zero.",
        "Line 42 of api/routes.py omits the auth decorator.",
        "middleware.js L92 forgets to await the async validator.",
    ],
)
def test_varied_file_line_diagnoses_reach_resume_brief(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, diagnosis: str
) -> None:
    fake_home = tmp_path / "home"
    repo = tmp_path / "diag-repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))

    sess = fake_home / ".claude" / "projects" / "diag-repo" / "s1.jsonl"
    _write_claude_session(
        sess,
        cwd=str(repo),
        messages=[
            ("user", "Investigate the failure."),
            ("assistant", diagnosis),
        ],
        mtime=time.time(),
    )
    db_file = tmp_path / "diag.db"
    res = harvest_latest_for_repo(repo, db_path=str(db_file), home=fake_home, scope="repo:diag-repo")
    assert res["saved"] is True
    with MemoryOS(db_path=str(db_file)) as mem:
        brief = build_session_brief(mem, scope="repo:diag-repo", next_agent="cursor")
        assert diagnosis in brief["prompt"]


def test_semantic_constraint_detector_privacy_and_local_modes() -> None:
    calls: list[tuple[str, str]] = []

    class _FakeLLM:
        def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
            calls.append((system, user))
            return {"is_constraint": True, "confidence": 0.91, "reason": "prohibition"}

    fake = _FakeLLM()
    text = "For now, treat the legacy billing export as read-only."

    # Default allow_remote=False MUST NOT send transcript text to llm_client.
    res_blocked = detect_constraint_semantic(text, llm_client=fake, allow_remote=False)
    assert calls == []
    assert res_blocked.mode == "rules"

    # Explicit opt-in allow_remote=True allows llm_client call.
    res_allowed = detect_constraint_semantic(text, llm_client=fake, allow_remote=True)
    assert len(calls) == 1
    assert calls[0][1] == text
    assert res_allowed.mode == "semantic_llm"
    assert res_allowed.is_constraint is True

    # Local embedding mode runs without network or llm_client.
    emb = HashEmbedder()
    res_local = detect_constraint_semantic(
        "Never bypass rate limiting for anonymous endpoints.",
        embedder=emb,
        use_rule_fallback=False,
    )
    assert res_local.mode == "semantic_embed"
    assert res_local.is_constraint is True
    assert len(calls) == 1

    # Pure rules fallback when neither embedder nor remote LLM is enabled.
    res_rule = detect_constraint_semantic("Do not run any migrations.")
    assert res_rule.mode == "rules"
    assert res_rule.is_constraint is True

    # RuleExtractor end-to-end: privacy guard + local semantic extraction of regex miss.
    unseen_constraint = "Please leave the GraphQL schema backward compatible for mobile apps."
    calls.clear()
    ext_blocked = RuleExtractor(semantic_llm_client=fake, allow_remote_semantic=False)
    _ = ext_blocked.extract(unseen_constraint, "repo:sem")
    assert calls == []

    ext_local = RuleExtractor(semantic_embedder=emb)
    drafts = ext_local.extract(unseen_constraint, "repo:sem")
    assert any(d.category == "Constraint" for d in drafts)
    assert calls == []


def test_harvester_semantic_wiring_and_session_event_scope_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    class _FakeLLM:
        def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
            calls.append((system, user))
            return {"is_constraint": True, "confidence": 0.9, "reason": "compat"}

    fake_home = tmp_path / "home"
    client_a = tmp_path / "client-a"
    (client_a / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))

    unseen = "Please leave the GraphQL schema backward compatible for mobile apps."
    sess = fake_home / ".claude" / "projects" / "client-a" / "s1.jsonl"
    _write_claude_session(
        sess,
        cwd=str(client_a),
        messages=[("user", unseen)],
        mtime=time.time(),
    )
    db_file = tmp_path / "sem_harvest.db"

    # Cross-scope Stop hook harvest must be rejected.
    hook_mismatch = harvest_session_event(
        {"cwd": str(client_a), "transcript_path": str(sess), "hook_event_name": "Stop"},
        agent_id="claude-code",
        db_path=str(db_file),
        repo_dir=client_a,
        scope="repo:client-b",
    )
    assert hook_mismatch["saved"] is False
    assert hook_mismatch["skipped_reason"] == "scope_mismatch"

    # allow_remote_semantic=False must never send transcript text to llm_client.
    res_blocked = harvest_latest_for_repo(
        client_a,
        db_path=str(db_file),
        home=fake_home,
        scope="repo:client-a",
        semantic_llm_client=_FakeLLM(),
        allow_remote_semantic=False,
    )
    assert res_blocked["saved"] is True
    assert calls == []
    assert unseen not in (res_blocked["checkpoint"]["constraints"] or [])

    # Local embedding semantic mode captures the unseen constraint into the brief.
    db_file2 = tmp_path / "sem_harvest2.db"
    res_local = harvest_latest_for_repo(
        client_a,
        db_path=str(db_file2),
        home=fake_home,
        scope="repo:client-a",
        semantic_embedder=HashEmbedder(),
    )
    assert res_local["saved"] is True
    assert unseen in res_local["checkpoint"]["constraints"]
    assert calls == []


