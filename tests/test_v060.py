"""Comprehensive v0.6.0 tests covering persistence, SSE, UI invariants, CLI, remote parity, and SDK."""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import threading
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from chronohmg import (
    AsyncChronoMemory,
    ChronoMemory,
    CompactReport,
    IngestAction,
    IngestResult,
    LangChainMemoryAdapter,
    LlamaIndexMemoryAdapter,
    MemoryBuilder,
    MemoryNode,
    RecallResult,
    RollbackReport,
    SecretDetectedError,
    make_async_fastapi_dependency,
    make_fastapi_dependency,
    remember_turns,
)
from chronohmg.cli import main as cli_main
from chronohmg.daemon.clients import connect_clients, disconnect_clients, get_client_statuses
from chronohmg.daemon.config import DaemonConfig
from chronohmg.daemon.http_server import create_http_server
from chronohmg.daemon.web_ui import render_brain_ui
from chronohmg.defaults import HashEmbedder
from chronohmg.models import BlameInfo, LifecycleState
from chronohmg.mos import MemoryOS


def _start_ephemeral_daemon(tmp_path: Path, *, token: str | None = None):
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(tmp_path / "brain.db"), auth_token=token)
    srv, runtime = create_http_server(cfg)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, runtime, f"http://127.0.0.1:{port}"


def _stop_daemon(srv: Any, runtime: Any) -> None:
    srv.shutdown()
    srv.server_close()
    runtime.close()


def test_daemon_persistence_across_restart_and_v050_compat(tmp_path: Path):
    db_path = tmp_path / "brain.db"

    # Simulate a v0.5.0 DB by creating base tables without the 3 new v0.6.0 tables.
    with MemoryOS(db_path=str(db_path)) as seed:
        seed.ingest("Always use PostgreSQL for prod.", turn_id="legacy_t1", scope="repo:legacy")
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("DROP TABLE IF EXISTS daemon_counters")
        conn.execute("DROP TABLE IF EXISTS daemon_agents")
        conn.execute("DROP TABLE IF EXISTS handoff_history")
        conn.commit()

    # Boot #1 on legacy v0.5.0 DB -> migrates cleanly with zero errors and persists metrics
    srv1, rt1, url1 = _start_ephemeral_daemon(tmp_path)
    try:
        rem = ChronoMemory.remote(url1, token=rt1.auth_token, agent_id="claude-code", default_scope="repo:legacy")
        r_add = rem.add("Always run pytest -q before merging.", turn_id="t2")
        mid = next(a.mem_id for a in r_add.actions if a.mem_id)
        rem.feedback(mid, "+", weight=2.0)
        assert rem.search("What is 14 * 7?") == []  # increments cne_bypasses
        rem.search("What test command do I run?")
        rem.handoff_save(
            task="Migrate auth",
            summary="Switched middleware to JWT",
            next_steps=["Verify expiry"],
            files_touched=["auth.py"],
            agent_id="claude-code",
        )
        st1 = rem.stats()
        assert st1["cne_bypass_rate"] > 0.0
    finally:
        _stop_daemon(srv1, rt1)

    # Boot #2 on same SQLite DB -> counters, agent last_seen_ts/stats, and handoff timeline survive!
    srv2, rt2, url2 = _start_ephemeral_daemon(tmp_path)
    try:
        auth_hdrs = {"Authorization": f"Bearer {rt2.auth_token}"}
        req_st = urllib.request.Request(f"{url2}/v1/stats", headers=auth_hdrs)
        with urllib.request.urlopen(req_st, timeout=3.0) as resp:
            st2 = json.loads(resp.read().decode("utf-8"))
        assert st2["cne_bypass_rate"] > 0.0

        req_ag = urllib.request.Request(f"{url2}/v1/agents", headers=auth_hdrs)
        with urllib.request.urlopen(req_ag, timeout=3.0) as resp:
            agents_payload = json.loads(resp.read().decode("utf-8"))
        cc = next(a for a in agents_payload["agents"] if a["agent_id"] == "claude-code")
        assert cc["last_seen_ts"] > 0
        assert cc["ingest_count"] >= 1
        assert cc["recall_count"] >= 1
        assert cc["handoff_saves"] >= 1

        req_tl = urllib.request.Request(f"{url2}/v1/handoff/timeline?scope=repo:legacy", headers=auth_hdrs)
        with urllib.request.urlopen(req_tl, timeout=3.0) as resp:
            tl = json.loads(resp.read().decode("utf-8"))
        assert len(tl["timeline"]) == 1
        assert tl["timeline"][0]["task"] == "Migrate auth"
        assert tl["timeline"][0]["agent_id"] == "claude-code"
    finally:
        _stop_daemon(srv2, rt2)


def test_sse_stream_emits_snapshot_and_live_events(tmp_path: Path):
    srv, rt, url = _start_ephemeral_daemon(tmp_path, token="tok-sse-test")
    received: list[tuple[str, str]] = []
    ready = threading.Event()
    done = threading.Event()

    def _consume() -> None:
        req = urllib.request.Request(
            f"{url}/v1/stream",
            headers={"Authorization": "Bearer tok-sse-test"},
        )
        cur_event = ""
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            assert "text/event-stream" in resp.headers.get("Content-Type", "")
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if line.startswith("event:"):
                    cur_event = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    received.append((cur_event, line.split(":", 1)[1].strip()))
                    if cur_event == "snapshot":
                        ready.set()
                    if any(ev == "activity" for ev, _ in received) and any(ev == "handoff" for ev, _ in received):
                        done.set()
                        break

    consumer = threading.Thread(target=_consume, daemon=True)
    consumer.start()
    try:
        assert ready.wait(timeout=3.0), "did not receive initial SSE snapshot"
        rem = ChronoMemory.remote(url, token="tok-sse-test", agent_id="opencode", default_scope="repo:sse")
        rem.add("Always run ruff check on src.", turn_id="sse1")
        rem.handoff_save("SSE check", "Live event confirmed", agent_id="opencode")
        assert done.wait(timeout=4.0), f"missing expected SSE events, got: {[e for e, _ in received]}"
        names = [e for e, _ in received]
        assert "snapshot" in names
        assert "activity" in names
        assert "handoff" in names
    finally:
        _stop_daemon(srv, rt)
        consumer.join(timeout=2.0)


def test_disconnect_clients_and_status_safe_isolation(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    # Pre-seed an unrelated MCP server & hook inside Claude Code and Cursor configs
    claude_json = home / ".claude.json"
    claude_json.write_text(json.dumps({"mcpServers": {"other_tool": {"command": "echo"}}}), encoding="utf-8")
    claude_settings = home / ".claude" / "settings.json"
    claude_settings.parent.mkdir(parents=True, exist_ok=True)
    claude_settings.write_text(
        json.dumps({"hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "echo user-hook"}]}]}}),
        encoding="utf-8",
    )
    cursor_json = home / ".cursor" / "mcp.json"
    cursor_json.parent.mkdir(parents=True, exist_ok=True)
    cursor_json.write_text("{corrupt-json", encoding="utf-8")

    connect_clients(
        daemon_url="http://127.0.0.1:7437",
        db_path=str(tmp_path / "b.db"),
        targets=["claude_code", "codex"],
        home=home,
        platform_name="linux",
        install_hooks=True,
        probe_mcp=False,
    )

    statuses = {s["target"]: s for s in get_client_statuses(home=home, platform_name="linux")}
    assert statuses["claude_code"]["connected"] is True
    assert statuses["codex"]["connected"] is True
    assert statuses["cursor"]["corrupt"] is True
    assert statuses["opencode"]["connected"] is False

    # Disconnect claude_code, codex, and corrupt cursor
    rep = disconnect_clients(targets=["claude_code", "codex", "cursor"], home=home, platform_name="linux")
    assert rep["clients"]["claude_code"]["status"] == "disconnected"
    assert rep["clients"]["claude_code"]["backup"] is not None
    assert rep["claude_code_hooks"]["status"] == "disconnected"
    assert rep["clients"]["codex"]["status"] == "disconnected"
    assert rep["clients"]["cursor"]["status"] == "error_corrupt_json"
    assert rep["ok"] is False  # corrupt cursor reported cleanly without overwriting

    # Unrelated server and user hook are preserved intact; corrupt file untouched
    claude_after = json.loads(claude_json.read_text(encoding="utf-8"))
    assert "chronohmg" not in claude_after["mcpServers"]
    assert "other_tool" in claude_after["mcpServers"]
    settings_after = json.loads(claude_settings.read_text(encoding="utf-8"))
    assert len(settings_after["hooks"]["Stop"]) == 1
    assert "user-hook" in settings_after["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert cursor_json.read_text(encoding="utf-8") == "{corrupt-json"


def test_web_ui_v060_static_invariants():
    html = render_brain_ui(version="0.6.0")
    assert "<select" not in html.lower()
    assert "innerHTML" not in html
    assert "outerHTML" not in html
    assert "insertAdjacentHTML" not in html
    assert "document.write" not in html
    # Zero external CDN links in script/link/img tags
    ext_refs = re.findall(r"""(?:src|href)=["']https?://[^"']+["']""", html, flags=re.IGNORECASE)
    assert ext_refs == [], f"Unexpected external URLs: {ext_refs}"
    assert ".conf-fill" in html and "display: block" in html or "display:block" in html
    assert "view-connections" in html
    assert "/v1/stream" in html
    assert "/v1/clients/" in html and "'disconnect'" in html and "'connect'" in html
    assert "handoff-card" in html
    assert "0 tokens · skipped" in html


def test_unified_cli_memory_and_daemon_verbs(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    db_file = str(tmp_path / "cli_brain.db")

    assert cli_main(["--db", db_file, "add", "Always run pytest -q before merging.", "--scope", "repo:cli", "--turn-id", "ct1", "--json"]) == 0
    add_out = json.loads(capsys.readouterr().out)
    mem_id = next(a["mem_id"] for a in add_out["actions"] if a["mem_id"])

    assert cli_main(["--db", db_file, "search", "What test command do I run?", "--scope", "repo:cli", "--json"]) == 0
    sr_out = json.loads(capsys.readouterr().out)
    assert sr_out["hits"] and sr_out["hits"][0]["id"] == mem_id

    assert cli_main(["--db", db_file, "recall", "test command", "--scope", "repo:cli", "--fmt", "markdown"]) == 0
    assert "pytest" in capsys.readouterr().out

    assert cli_main(["--db", db_file, "list", "--scope", "repo:cli", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["nodes"]) == 1

    assert cli_main(["--db", db_file, "history", mem_id]) == 0
    assert json.loads(capsys.readouterr().out)["node"]["id"] == mem_id

    assert cli_main(["--db", db_file, "explain", "test command", "--scope", "repo:cli"]) == 0
    assert json.loads(capsys.readouterr().out)["eligible_count"] >= 1

    export_file = tmp_path / "snap.json"
    assert cli_main(["--db", db_file, "export", "--scope", "repo:cli", "-o", str(export_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["nodes"] == 1
    assert export_file.is_file()

    assert cli_main(["--db", db_file, "forget", mem_id, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["deleted"] is True

    db2 = str(tmp_path / "cli_brain2.db")
    assert cli_main(["--db", db2, "import", str(export_file)]) == 0
    assert json.loads(capsys.readouterr().out)["imported"] == 1

    # Classic v0.5.0 kernel commands remain backward-compatible
    assert cli_main(["--db", db_file, "status"]) == 0
    assert "hot_l0_total" in json.loads(capsys.readouterr().out)
    assert cli_main(["--db", db_file, "demo", "--plain", "--json"]) == 0
    assert "turns" in json.loads(capsys.readouterr().out)

    # Delegated daemon verbs work through the unified chronohmg entrypoint
    assert cli_main(["init-config", "--db", db_file]) == 0
    assert "claude_code" in json.loads(capsys.readouterr().out)
    assert cli_main(["agents", "--json"]) == 0
    assert "clients" in json.loads(capsys.readouterr().out)
    assert cli_main(["disconnect", "--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True


def test_full_remote_parity_sync_and_async(tmp_path: Path):
    srv, rt, url = _start_ephemeral_daemon(tmp_path)
    try:
        rem = ChronoMemory.remote(url, token=rt.auth_token, agent_id="parity", default_scope="repo:p")
        res_list = rem.add_many(
            [
                "Always use PostgreSQL for prod storage.",
                {"text": "Keep API latency below 50 ms.", "turn_id": "pt2"},
            ]
        )
        assert len(res_list) == 2
        id1 = next(a.mem_id for a in res_list[0].actions if a.mem_id)
        id2 = next(a.mem_id for a in res_list[1].actions if a.mem_id)
        rem.feedback(id1, "+", weight=2.0)
        rem.feedback(id2, "+", weight=2.0)

        # Hybrid remote search now carries real IDs, confidence, category, and scores!
        hits = rem.search("What db do we use in prod?")
        assert hits and hits[0].id and hits[0].confidence > 0.0 and hits[0].score > 0.0

        assert rem.get(id1) is not None
        assert len(rem.get_all(scope="repo:p")) == 2
        assert rem.explain("prod db", scope="repo:p")["eligible_count"] >= 2
        assert len(rem.timetravel(1.0, scope="repo:p")) >= 0

        snap = rem.export_data(scope="repo:p")
        assert len(snap["nodes"]) == 2
        with pytest.raises(ValueError, match="confirm=True"):
            rem.delete_all(scope="repo:p")
        assert rem.delete_all(scope="repo:p", confirm=True) == 2
        assert rem.get_all(scope="repo:p") == []

        imp = rem.import_data(snap)
        assert imp["imported"] == 2
        assert len(rem.get_all(scope="repo:p")) == 2

        # Async parity over HTTP
        async def _check_async() -> None:
            async with ChronoMemory.remote(url, token=rt.auth_token, agent_id="async-parity", default_scope="repo:ap").as_async() as amem:
                assert isinstance(amem, AsyncChronoMemory)
                r_ap = await amem.add_many(["Always run mypy strict.", "Backend runs on FastAPI."])
                for res in r_ap:
                    mid_ap = next(a.mem_id for a in res.actions if a.mem_id)
                    await amem.feedback(mid_ap, "+", weight=2.0)
                assert len(await amem.get_all(scope="repo:ap")) == 2
                ok, _count, _msg = await amem.verify_archive()
                assert ok is True
                assert await amem.delete_all(scope="repo:ap", confirm=True) == 2

        asyncio.run(_check_async())
    finally:
        _stop_daemon(srv, rt)


class _InMemoryStubBackend:
    """Minimal custom backend validating the pluggable MemoryBackend protocol."""

    def __init__(self) -> None:
        self.items: dict[str, str] = {}

    @property
    def mode(self) -> str:
        return "stub"

    def add_text(self, text: str, *, scope: str, source_tier: str = "explicit", agent_id: str = "sdk", turn_id: str | None = None) -> IngestResult:
        mid = f"stub_{len(self.items) + 1}"
        self.items[mid] = text
        return IngestResult(turn_id=turn_id or mid, tau=float(len(self.items)), actions=[IngestAction("activated", mid, text, 0.9, "stub")])

    def context(self, query: str, *, scope: str, budget: int, fmt: str = "markdown", force: bool = False) -> RecallResult:
        return RecallResult(query=query, scope=scope, context="", bypassed=False, tokens_used=1, budget=budget, memory_ids=list(self.items.keys()), reason="stub")

    def get(self, mem_id: str) -> MemoryNode | None:
        return None

    def get_all(self, *, scope: str | None = None, state: LifecycleState | str | None = "active", category: str | None = None, limit: int = 100) -> list[MemoryNode]:
        return []

    def update(self, mem_id: str, text: str, *, category: str | None = None, turn_id: str | None = None, agent_id: str = "sdk") -> IngestAction:
        return IngestAction("replaced", mem_id, text, 0.9, "stub")

    def delete(self, mem_id: str, *, agent_id: str = "sdk", reason: str = "user_deleted") -> bool:
        return self.items.pop(mem_id, None) is not None

    def delete_all(self, *, scope: str, agent_id: str = "sdk") -> int:
        n = len(self.items)
        self.items.clear()
        return n

    def feedback(self, mem_id: str, direction: str, *, weight: float = 1.0, agent_id: str = "sdk") -> MemoryNode | None:
        return None

    def history(self, mem_id: str) -> BlameInfo | None:
        return None

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        return RollbackReport(turn_id=turn_id, dry_run=dry_run, purged=[], downgraded=[], restored_prev=[])

    def timetravel(self, tau: float, *, scope: str) -> list[MemoryNode]:
        return []

    def explain(self, query: str, *, scope: str, budget: int | None = None, top_k: int = 10) -> dict[str, Any]:
        return {"candidates": [{"id": k, "pi": v, "cosine": 0.9, "confidence": 0.9, "scope": scope, "category": "Project", "token_cost": 4} for k, v in self.items.items()]}

    def compact(self, *, force: bool = False) -> CompactReport:
        return CompactReport(evicted=0, compacted=0, cold_total=0, remaining_hot=len(self.items))

    def verify_archive(self) -> tuple[bool, int, str]:
        return True, 0, "ok"

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        return {"nodes": []}

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        return {"imported": 0, "skipped": 0, "blocked": 0}

    def stats(self) -> dict[str, Any]:
        return {"mode": "stub", "count": len(self.items)}

    def close(self) -> None:
        return None


def test_builder_custom_backend_integrations_and_synonym_recall():
    # HashEmbedder model_id stays backward-compatible while boosting synonym similarity
    emb = HashEmbedder(256)
    assert emb.model_id == "hash:sha256-123gram:256"
    v_doc = emb.embed_doc("Our production database is PostgreSQL.")
    v_syn = emb.embed_query("Which db do we use in prod?")
    cos_syn = sum(a * b for a, b in zip(v_doc, v_syn, strict=True))
    assert cos_syn > 0.25

    # Pluggable custom backend through MemoryBuilder
    stub = _InMemoryStubBackend()
    custom_mem = MemoryBuilder().backend(stub).scope("repo:custom").build()
    assert "mode='stub'" in repr(custom_mem)
    custom_mem.add("Custom rule")
    assert custom_mem.stats()["count"] == 1
    assert custom_mem.search("rule")[0].text == "Custom rule"

    # Fluent builder + integrations
    with MemoryBuilder().in_memory().budget(512).scope("repo:int").strict_scope().vector_pack("int8").build() as mem:
        lc = LangChainMemoryAdapter(mem, scope="repo:int")
        assert lc.memory_variables == ["history"]
        lc.save_context({"input": "Always use PostgreSQL for production storage."}, {"output": "ok"})
        assert "PostgreSQL" in lc.load_memory_variables({"input": "What db do we use?"})["history"]
        assert lc.load_memory_variables({"input": "What is 12 + 34?"})["history"] == ""
        lc.clear()
        assert mem.get_all(scope="repo:int") == []

        li = LlamaIndexMemoryAdapter(mem, scope="repo:int")
        li.put({"role": "user", "content": "Always run ruff format in CI."})
        assert len(li.get("Which formatter do we use?")) == 1
        assert li.get("What is 5 * 5?") == []
        li.reset()

        dep = make_fastapi_dependency(mem)
        gen = dep()
        assert next(gen) is mem
        gen.close()

        async def _check_async_dep_and_deco() -> None:
            adep = make_async_fastapi_dependency(lambda: MemoryBuilder().in_memory().build_async())
            agen = adep()
            inst = await agen.__anext__()
            assert isinstance(inst, AsyncChronoMemory)
            with pytest.raises(StopAsyncIteration):
                await agen.__anext__()

            @remember_turns(mem, scope="repo:int", query_arg="prompt", inject_kwarg="ctx")
            def sync_fn(prompt: str, ctx: str = "") -> str:
                return ctx

            @remember_turns(mem, scope="repo:int", query_arg="prompt", inject_kwarg="ctx")
            async def async_fn(prompt: str, ctx: str = "") -> str:
                return ctx

            sync_fn("Always deploy our website on Vercel.")
            got_sync = sync_fn("Where is our site hosted?")
            assert "Vercel" in got_sync
            got_async = await async_fn("Where is our link deployed?")
            assert "Vercel" in got_async

            with pytest.raises(SecretDetectedError):
                sync_fn("key=sk-testfake0000000000000000000000000000000000000000")

        asyncio.run(_check_async_dep_and_deco())
