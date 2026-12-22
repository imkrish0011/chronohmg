"""Phase 4 UX, CLI workflows, Control Center /ui, and documentation tests (written failing-first)."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import re
import subprocess
import threading

import pytest

from chronohmg.cli import main as cli_main
from chronohmg.daemon.config import DaemonConfig
from chronohmg.daemon.doctor import format_doctor_report, run_doctor
from chronohmg.daemon.http_server import create_http_server
from chronohmg.daemon.web_ui import render_brain_ui


def _make_git_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(path), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(path), check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(path), check=True)
    (path / "auth.py").write_text("def login():\n    return False\n", encoding="utf-8")
    subprocess.run(["git", "add", "auth.py"], cwd=str(path), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(path), check=True)
    (path / "auth.py").write_text("def login():\n    return True  # rotate token\n", encoding="utf-8")
    return path


def test_doctor_includes_auth_token_check_and_plain_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "brain.db"
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    rep_missing = run_doctor(db_path=str(db_file), home=fake_home, daemon_url="http://127.0.0.1:19999")
    ids = {c["id"]: c for c in rep_missing["checks"]}
    assert "auth_token" in ids
    assert ids["auth_token"]["status"] == "warn"
    assert "setup" in (ids["auth_token"]["hint"] or "").lower()

    (tmp_path / "daemon.token").write_text("a" * 44 + "\n", encoding="utf-8")
    rep_ok = run_doctor(db_path=str(db_file), home=fake_home, daemon_url="http://127.0.0.1:19999")
    ids_ok = {c["id"]: c for c in rep_ok["checks"]}
    assert ids_ok["auth_token"]["status"] == "ok"

    monkeypatch.setenv("NO_COLOR", "1")
    rendered = format_doctor_report(rep_ok, use_color=True)
    assert "\x1b[" not in rendered


def test_setup_workflow_isolated_dry_run_and_live(tmp_path: Path):
    from chronohmg.daemon.workflows import run_setup

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    repo = _make_git_repo(tmp_path / "repo")
    db_file = tmp_path / "state" / "brain.db"

    dry = run_setup(
        db_path=str(db_file),
        home=fake_home,
        repo_dir=repo,
        dry_run=True,
        probe_mcp=False,
    )
    assert dry["ok"] is True
    assert dry["dry_run"] is True
    assert not (tmp_path / "state" / "daemon.token").exists()
    assert not db_file.exists()

    live = run_setup(
        db_path=str(db_file),
        home=fake_home,
        repo_dir=repo,
        dry_run=False,
        probe_mcp=False,
    )
    assert live["ok"] is True
    assert (tmp_path / "state" / "daemon.token").is_file()
    assert db_file.is_file()
    assert (repo / "AGENTS.md").is_file()
    assert (fake_home / ".claude" / "settings.json").is_file()
    assert "auth_token" in {c["id"] for c in live["doctor"]["checks"]}


def test_switch_workflow_harvests_and_prepares_target_agent(tmp_path: Path):
    from chronohmg.daemon.workflows import run_switch

    fake_home = tmp_path / "home"
    repo = _make_git_repo(tmp_path / "repo")
    db_file = tmp_path / "state" / "brain.db"
    claude_dir = fake_home / ".claude" / "projects" / "repo"
    claude_dir.mkdir(parents=True)
    transcript = claude_dir / "session.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "user",
                        "cwd": str(repo),
                        "message": {
                            "role": "user",
                            "content": "Fix token rotation in auth.py. Don't touch the payments module.",
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "cwd": str(repo),
                        "message": {
                            "role": "assistant",
                            "content": "Switched to HS256 check in auth.py. FAILED tests/test_auth.py::test_rotate. Next step: add rotation expiry test.",
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    out = run_switch(
        "codex",
        db_path=str(db_file),
        home=fake_home,
        repo_dir=repo,
        budget=480,
        connect_target=True,
    )
    assert out["ok"] is True
    assert out["target_agent"] == "codex"
    assert out["harvest"]["found"] is True
    brief = out["brief"]["prompt"]
    assert "BEGIN_CHRONOHMG_DATA" in brief
    assert "payments" in brief.lower()
    assert "auth.py" in brief
    assert "test_rotate" in brief
    assert "rotation expiry" in brief.lower()
    assert "src:claude-code" in brief
    assert (fake_home / ".codex" / "config.toml").is_file()


def test_cli_setup_and_switch_help_and_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    repo = _make_git_repo(tmp_path / "repo")
    db_file = tmp_path / "brain.db"
    rc_setup = cli_main(["setup", "--dry-run", "--plain", "--json", "--db", str(db_file), "--repo-dir", str(repo), "--no-probe"])
    assert rc_setup == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True

    rc_switch = cli_main(
        ["switch", "claude", "--no-connect", "--plain", "--json", "--db", str(db_file), "--repo-dir", str(repo)]
    )
    assert rc_switch == 0
    sw_payload = json.loads(capsys.readouterr().out)
    assert sw_payload["target_agent"] == "claude-code"
    assert "prompt" in sw_payload["brief"]


def test_ui_has_live_task_card_edit_delete_undo_and_no_unsafe_patterns():
    html = render_brain_ui(version="0.7.0")
    assert "Where did I leave off?" in html
    assert "ho-constraints" in html
    assert "ho-decisions" in html
    assert "ho-failing" in html
    assert "ho-source-badge" in html
    assert "handoff-timeline-strip" in html
    assert "copy-handoff-btn" in html
    assert "toggle-prompt-btn" in html
    assert "vault-search" in html
    assert "/v1/replace" in html
    assert "/v1/nodes/restore" in html
    assert "Undo" in html
    assert "data-theme" in html
    assert "#FF5D1F" in html
    assert "X-ChronoHMG-UI" in html
    assert "same-origin" in html

    # Strict invariants: zero <select>, zero external CDNs, zero unsafe DOM sinks
    assert "<select" not in html.lower()
    assert not re.search(r"<(?:script|link|img)[^>]+(?:src|href)\s*=\s*['\"]https?://", html, re.IGNORECASE)
    assert not re.search(r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b", html)


def test_restore_endpoint_supports_authenticated_undo_after_delete(tmp_path: Path):
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(tmp_path / "brain.db"))
    srv, rt = create_http_server(cfg)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        tok = (tmp_path / "daemon.token").read_text(encoding="utf-8").strip()
        ing = rt.mem.ingest("Always run pytest -q before pushing.", scope="repo:u", turn_id="t1")
        mem_id = ing.actions[0].mem_id
        assert mem_id is not None

        def _req(method: str, path: str, body: dict | None = None, auth: bool = True) -> tuple[int, dict]:
            conn = http.client.HTTPConnection("127.0.0.1", cfg.port, timeout=5)
            hdrs = {"Host": f"127.0.0.1:{cfg.port}"}
            if auth:
                hdrs["Authorization"] = f"Bearer {tok}"
            raw_b = None
            if body is not None:
                hdrs["Content-Type"] = "application/json"
                raw_b = json.dumps(body).encode("utf-8")
            conn.request(method, path, body=raw_b, headers=hdrs)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        # Unauthenticated restore must be rejected
        st_unauth, _ = _req("POST", "/v1/nodes/restore", {"mem_id": mem_id}, auth=False)
        assert st_unauth == 401

        # Delete then restore
        st_del, _ = _req("DELETE", f"/v1/nodes/{mem_id}?agent_id=web-ui")
        assert st_del == 200
        assert rt.mem.store.get_node(mem_id).state.value == "stale"

        st_res, data_res = _req("POST", "/v1/nodes/restore", {"mem_id": mem_id, "agent_id": "web-ui"})
        assert st_res == 200
        assert data_res["restored"] is True
        assert rt.mem.store.get_node(mem_id).state.value == "active"
    finally:
        srv.shutdown()
        srv.server_close()
        rt.close()


def test_readme_covers_quickstart_matrix_security_and_migration():
    readme = Path(__file__).resolve().parents[1] / "README.md"
    txt = readme.read_text(encoding="utf-8")
    assert "chronohmg setup" in txt
    assert "chronohmg switch" in txt
    assert "unsupported" in txt.lower()
    assert "claude-desktop" in txt.lower()
    assert "daemon.token" in txt
    assert "0.7.0" in txt
    assert "v0.6.0" in txt
    assert "migration" in txt.lower() or "breaking" in txt.lower()
