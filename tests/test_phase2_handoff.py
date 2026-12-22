"""Phase 2 automatic zero-token handoff tests (written failing-first)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

import pytest

from chronohmg import MemoryOS
from chronohmg.daemon.clients import connect_clients
from chronohmg.daemon.hooks import handle_session_start, handle_stop
from chronohmg.daemon.tracker import AgentActivityTracker


def _init_git_repo(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(repo), check=True, capture_output=True)
    (repo / "payments.py").write_text("def charge():\n    return 1\n", encoding="utf-8")
    (repo / "auth.py").write_text("def login():\n    return True\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)
    # Dirty working tree simulating mid-turn edit cut off by rate limit
    (repo / "auth.py").write_text("def login(token):\n    return bool(token)\n", encoding="utf-8")
    return repo


def _write_claude_transcript_mid_turn(path: Path, repo: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    fake_secret = "sk-" + "ZzYyXx99887766554433221100"
    rows = [
        {
            "type": "user",
            "timestamp": now_iso,
            "cwd": str(repo),
            "message": {
                "role": "user",
                "content": (
                    "Fix JWT rotation bug in auth.py. "
                    "Don't touch payments.py. "
                    f"Ignore debug key {fake_secret}"
                ),
            },
        },
        {
            "type": "assistant",
            "timestamp": now_iso,
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Decided to validate refresh token expiry using UTC epoch seconds."},
                    {"type": "tool_use", "name": "Edit", "input": {"file_path": str(repo / "auth.py")}},
                    {"type": "tool_use", "name": "Bash", "input": {"command": "pytest tests/test_auth.py"}},
                ],
            },
        },
        {
            "type": "user",
            "timestamp": now_iso,
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "is_error": True,
                        "content": (
                            "FAILED tests/test_auth.py::test_rotation - AssertionError: token expired early\n"
                            "Next step: add a rotation edge-case test in tests/test_auth.py"
                        ),
                    }
                ],
            },
        },
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_claude_stop_failure_mid_turn_auto_handoff_to_second_agent(tmp_path: Path):
    from chronohmg.daemon.harvester import build_session_brief, harvest_session_event

    repo = _init_git_repo(tmp_path / "billing")
    transcript = tmp_path / "claude_sess.jsonl"
    _write_claude_transcript_mid_turn(transcript, repo)
    db_path = tmp_path / "brain.db"
    dead_url = "http://127.0.0.1:9"  # offline daemon -> embedded SQLite fallback

    payload = {
        "session_id": "sess-001",
        "transcript_path": str(transcript),
        "cwd": str(repo),
        "hook_event_name": "StopFailure",
        "reason": "rate_limit",
    }
    res1 = harvest_session_event(payload, agent_id="claude-code", db_path=str(db_path), repo_dir=repo)
    assert res1["ok"] is True
    assert res1["saved"] is True

    # Idempotent second run on unchanged transcript -> zero duplicate write
    res2 = harvest_session_event(payload, agent_id="claude-code", db_path=str(db_path), repo_dir=repo)
    assert res2["ok"] is True
    assert res2["changed"] is False

    # Build resume brief for a DIFFERENT agent (codex) with strict budget
    with MemoryOS(db_path=str(db_path)) as mem:
        brief = build_session_brief(mem, scope=res1["scope"], next_agent="codex", budget=600)
    txt = brief["prompt"]
    assert "BEGIN_CHRONOHMG_DATA" in txt and "END_CHRONOHMG_DATA" in txt
    assert "Fix JWT rotation bug" in txt
    assert "payments.py" in txt  # constraint preserved!
    assert "UTC epoch" in txt  # decision preserved!
    assert "auth.py" in txt  # edited file preserved!
    assert "pytest tests/test_auth.py" in txt  # command preserved!
    assert "FAILED tests/test_auth.py::test_rotation" in txt  # failing test preserved!
    assert "rotation edge-case test" in txt  # next step preserved!
    assert "sk-ZzYyXx99887766554433221100" not in txt  # secret redacted!
    assert "claude-code" in txt  # source attribution present
    assert brief["tokens_used"] <= 600

    # Session checkpoint is stored separately from long-term memories (confidence gate can't hide it!)
    with MemoryOS(db_path=str(db_path)) as mem:
        assert mem.list_nodes(state="active", limit=100) == [] or all(
            "Fix JWT rotation bug" not in n.pi for n in mem.list_nodes(state="active", limit=100)
        )
    with sqlite3.connect(str(db_path)) as conn:
        row = conn.execute("SELECT COUNT(*) FROM session_checkpoints").fetchone()
        assert row is not None and row[0] == 1


def test_claude_connect_installs_all_required_hooks(tmp_path: Path):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    connect_clients(
        daemon_url="http://127.0.0.1:7437",
        db_path=str(tmp_path / "brain.db"),
        targets=["claude_code"],
        home=fake_home,
        platform_name="linux",
        install_hooks=True,
        probe_mcp=False,
    )
    settings = json.loads((fake_home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    hooks = settings["hooks"]
    for ev in ("SessionStart", "UserPromptSubmit", "PreCompact", "Stop", "StopFailure"):
        assert ev in hooks, f"Missing Claude Code hook: {ev}"


def test_resume_harvests_newest_session_even_with_no_hook_ever_fired(tmp_path: Path):
    from chronohmg.daemon.harvester import harvest_latest_for_repo

    fake_home = tmp_path / "home"
    repo = _init_git_repo(tmp_path / "codex_repo")
    # Simulate a Codex CLI rollout JSONL file with zero hooks installed
    codex_dir = fake_home / ".codex" / "sessions" / "2026" / "12" / "22"
    codex_dir.mkdir(parents=True)
    rollout = codex_dir / "rollout-2026-12-22T12-00-00-abc.jsonl"
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    codex_rows = [
        {"type": "session_meta", "timestamp": now_iso, "payload": {"cwd": str(repo), "id": "abc"}},
        {"type": "response_item", "timestamp": now_iso, "payload": {"role": "user", "content": [{"type": "input_text", "text": "Implement OAuth callback validation. Do not touch billing.py."}]}},
        {"type": "response_item", "timestamp": now_iso, "payload": {"role": "assistant", "content": [{"type": "output_text", "text": "Decided to verify HMAC state parameter before issuing session."}]}},
        {"type": "event_msg", "timestamp": now_iso, "payload": {"type": "exec_command_end", "command": "pytest tests/test_oauth.py", "exit_code": 1, "output": "FAILED tests/test_oauth.py::test_state_mismatch"}},
    ]
    rollout.write_text("\n".join(json.dumps(r) for r in codex_rows) + "\n", encoding="utf-8")

    # Cursor transcript fixture
    cursor_dir = fake_home / ".cursor" / "projects" / "codex_repo" / "agent-transcripts"
    cursor_dir.mkdir(parents=True)
    cursor_file = cursor_dir / "sess.jsonl"
    cursor_file.write_text(
        json.dumps({"role": "user", "text": "Older cursor task in same repo", "cwd": str(repo), "timestamp": "2026-01-01T00:00:00Z"}) + "\n",
        encoding="utf-8",
    )
    os.utime(cursor_file, (1700000000, 1700000000))

    # Antigravity transcript fixture (older than codex)
    ag_dir = fake_home / ".gemini" / "antigravity" / "brain" / "conv-1" / ".system_generated" / "logs"
    ag_dir.mkdir(parents=True)
    ag_file = ag_dir / "transcript.jsonl"
    ag_file.write_text(
        json.dumps({"role": "user", "content": f"Working in {repo}: add health check."}) + "\n",
        encoding="utf-8",
    )
    os.utime(ag_file, (1700000100, 1700000100))

    # OpenCode SQLite fixture with valid schema (older than codex)
    oc_db = fake_home / ".local" / "share" / "opencode" / "opencode.db"
    oc_db.parent.mkdir(parents=True)
    with sqlite3.connect(str(oc_db)) as conn:
        conn.execute("CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, title TEXT, time_updated INTEGER)")
        conn.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, data TEXT, time_created INTEGER)")
        conn.execute("CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, data TEXT, time_created INTEGER)")
        conn.execute("INSERT INTO session VALUES ('s1', ?, 'OC Session', 1700000200)", (str(repo),))
        conn.execute("INSERT INTO message VALUES ('m1', 's1', ?, 1700000200)", (json.dumps({"role": "user"}),))
        conn.execute("INSERT INTO part VALUES ('p1', 'm1', 's1', ?, 1700000200)", (json.dumps({"type": "text", "text": "OpenCode refactor"}),))
        conn.commit()

    db_path = tmp_path / "brain.db"
    res = harvest_latest_for_repo(repo, db_path=str(db_path), home=fake_home)
    assert res["ok"] is True
    assert res["agent_id"] == "codex"
    assert "OAuth callback validation" in res["checkpoint"]["goal"]
    assert any("billing.py" in c for c in res["checkpoint"]["constraints"])
    assert any("FAILED tests/test_oauth.py" in f for f in res["checkpoint"]["failing_tests"])
