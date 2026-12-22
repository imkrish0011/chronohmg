"""Comprehensive test suite for ChronoHMG v0.5.0 high-level SDK, tools, async, and remote mode."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from chronohmg import (
    AsyncChronoMemory,
    ChronoHMGError,
    ChronoMemory,
    MemoryHit,
    SecretDetectedError,
    build_tool_schemas,
    dispatch_tool,
)
from chronohmg.daemon.config import DaemonConfig
from chronohmg.daemon.http_server import create_http_server


def test_mem0_style_crud_and_multi_tenant_isolation():
    with ChronoMemory(budget=640) as mem:
        # Plain string + descriptive deployment fact (previously dropped by older extractor!)
        r1 = mem.add(
            "Always run pytest -q before merging. Our live site runs at chronohmg.justkrish.me on Vercel. Haha grabbed a cup of chai.",
            user_id="alice",
            turn_id="t1",
        )
        statuses = {a.pi: a.status for a in r1.actions}
        assert any("pytest" in k and v == "activated" for k, v in statuses.items())
        assert any("chronohmg.justkrish.me" in k and v == "activated" for k, v in statuses.items())
        assert any("chai" in k and v == "dropped" for k, v in statuses.items())

        # Bob lives in a completely isolated namespace
        mem.add("I prefer Rust and Actix for backend services.", user_id="bob", turn_id="tb1")

        alice_hits = mem.search("What site URL and test command do I use?", user_id="alice")
        assert alice_hits
        assert all(isinstance(h, MemoryHit) for h in alice_hits)
        assert all("Rust" not in h.text for h in alice_hits)
        assert any("chronohmg.justkrish.me" in h.text for h in alice_hits)

        # CNE zero-token bypass returns [] cleanly
        assert mem.search("What is 25 * 4?", user_id="alice") == []

        alice_all = mem.get_all(user_id="alice")
        assert len(alice_all) == 2
        target = alice_all[0]

        # Update preserves history via Replaces chain
        upd = mem.update(target.id, "Always run pytest -q and ruff check before merging.", turn_id="t2")
        assert upd.status == "replaced"
        assert upd.mem_id is not None
        hist = mem.history(upd.mem_id)
        assert hist is not None
        assert len(hist.replaces_chain) == 1

        # Feedback shifts Beta confidence cleanly
        up_node = mem.feedback(upd.mem_id, "+", weight=2.0)
        assert up_node is not None
        assert up_node.confidence > 0.85

        # Soft delete removes from active recall immediately
        assert mem.delete(upd.mem_id) is True
        assert mem.delete("mem_does_not_exist") is False
        assert all(n.id != upd.mem_id for n in mem.get_all(user_id="alice"))

        # delete_all requires confirm=True
        with pytest.raises(ValueError, match="confirm=True"):
            mem.delete_all(user_id="bob")
        assert mem.delete_all(user_id="bob", confirm=True) == 1
        assert mem.get_all(user_id="bob") == []


def test_chat_messages_inject_and_session_loop():
    with ChronoMemory(budget=512) as mem:
        mem.add(
            [
                {"role": "system", "content": "You are a helpful coding assistant."},
                {"role": "user", "content": "Always use uv and Python 3.12 in my projects."},
                {"role": "assistant", "content": "Haha nice weather today, sure thing!"},
            ],
            user_id="krish",
        )

        # General math query -> inject leaves messages completely untouched (0 tokens wasted!)
        trivial = [{"role": "user", "content": "What is 100 divided by 4?"}]
        assert mem.inject(trivial, user_id="krish") == trivial

        # Personal query -> inject prepends compact memory system message
        personal = [{"role": "user", "content": "Which Python version should I use in my project?"}]
        injected = mem.inject(personal, user_id="krish")
        assert injected[0]["role"] == "system"
        assert "Python 3.12" in injected[0]["content"]

        # Stateful MemorySession end-to-end
        seen_prompts: list[list[dict[str, str]]] = []

        def fake_llm(msgs: list[dict[str, str]]) -> str:
            seen_prompts.append(msgs)
            return "Got it!"

        sess = mem.session(user_id="dev", session_id="s1")
        sess.run("I prefer TypeScript strict mode for frontend apps.", fake_llm)
        sess.run("What frontend mode do I prefer?", fake_llm)
        assert any("TypeScript" in m["content"] for m in seen_prompts[-1] if m["role"] == "system")


def test_export_import_explain_timetravel_and_secret_block():
    with ChronoMemory() as src:
        src.add("Always use PostgreSQL for production storage.", scope="repo:api", turn_id="t1")
        src.add("Keep API latency below 50 ms on prod routes.", scope="repo:api", turn_id="t2")

        # Secret blocked on add()
        with pytest.raises(SecretDetectedError):
            src.add("Use key sk-testfake0000000000000000000000000000000000000000 for testing.", scope="repo:api")

        # Explain plan is non-mutating and reports CNE + candidate blend
        plan = src.explain("What database do we use in repo:api?", scope="repo:api")
        assert plan["cne_needs_memory"] is True
        assert plan["eligible_count"] >= 2
        assert plan["candidates"][0]["blended_score"] > 0.0

        # Time-travel returns exact snapshot at early clock
        early = src.timetravel(1.0, scope="repo:api")
        assert len(early) == 1

        # Portable snapshot export + import into clean brain (blocks injected secrets too!)
        snap = src.export_data(scope="repo:api")
        snap["nodes"].append(
            {
                "id": "mem_evil_secret",
                "pi": "token=sk-testfake0000000000000000000000000000000000000000",
                "scope": "repo:api",
                "category": "Security",
            }
        )
        with ChronoMemory() as dst:
            report = dst.import_data(snap)
            assert report["imported"] == 2
            assert report["blocked"] == 1
            assert len(dst.get_all(scope="repo:api")) == 2


def test_self_editing_tools_openai_and_anthropic():
    oai = build_tool_schemas("openai")
    ant = build_tool_schemas("anthropic")
    assert len(oai) == 8 and oai[0]["type"] == "function"
    assert len(ant) == 8 and "input_schema" in ant[0]
    with pytest.raises(ValueError, match="Unsupported tool schema format"):
        build_tool_schemas("graphql")

    with ChronoMemory() as mem:
        save_res = mem.execute_tool(
            "memory_save",
            json.dumps({"text": "Always use ruff format in CI.", "source_tier": "explicit"}),
            user_id="sam",
        )
        assert save_res["ok"] is True
        mem_id = save_res["actions"][0]["mem_id"]

        search_res = dispatch_tool(mem, "memory_search", {"query": "What formatter do we use?"}, user_id="sam")
        assert search_res["ok"] is True and search_res["count"] >= 1

        # Secret blocked safely without crashing agent loop
        sec_res = mem.execute_tool(
            "memory_save",
            {"text": "API key sk-testfake0000000000000000000000000000000000000000"},
            user_id="sam",
        )
        assert sec_res["ok"] is False and sec_res["error"] == "secret_blocked"

        bad_json = mem.execute_tool("memory_search", "{not-json", user_id="sam")
        assert bad_json["ok"] is False

        forget_res = mem.execute_tool("memory_forget", {"mem_id": mem_id}, user_id="sam")
        assert forget_res["ok"] is True

        stats_res = mem.execute_tool("memory_stats", {})
        assert stats_res["ok"] is True


def test_async_client_and_provider_presets(monkeypatch):
    async def _run():
        async with ChronoMemory().as_async() as amem:
            assert isinstance(amem, AsyncChronoMemory)
            await amem.add("Always run mypy strict on src.", user_id="async_u", turn_id="at1")
            hits = await amem.search("What type checker do I run?", user_id="async_u")
            assert len(hits) >= 1
            msgs = await amem.inject([{"role": "user", "content": "What is 9 + 1?"}], user_id="async_u")
            assert len(msgs) == 1
            st = await amem.stats()
            assert st["hot_l0_total"] >= 1
            plan = await amem.explain("mypy strict", user_id="async_u")
            assert plan["eligible_count"] >= 1
            undo = await amem.undo_turn("at1", dry_run=True)
            assert undo.turn_id == "at1"

    asyncio.run(_run())

    # Provider preset factories wire cleanly without requiring live network calls
    ollama = ChronoMemory.from_ollama(embed_model=None)
    assert "ChronoMemory(" in repr(ollama)
    ollama.close()

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        ChronoMemory.from_openai()

    gem = ChronoMemory.from_gemini(api_key="dummy-placeholder-not-used")
    gem.close()
    groq = ChronoMemory.from_groq(api_key="dummy-placeholder-not-used")
    groq.close()


def test_remote_http_mode_against_ephemeral_daemon(tmp_path):
    cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(tmp_path / "brain.db"))
    srv, runtime = create_http_server(cfg)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        rem = ChronoMemory.remote(f"http://127.0.0.1:{port}", token=runtime.auth_token, agent_id="sdk-test")
        r = rem.add("Always deploy frontend with Vite on Vercel.", scope="repo:web", turn_id="rt1")
        # HTTP callers are capped to inferred (staged) until corroborated via feedback or explicit local write
        assert any(a.status == "staged" for a in r.actions)
        mem_id = next(a.mem_id for a in r.actions if a.mem_id)
        fb = rem.feedback(mem_id, "+", weight=2.0)
        assert fb is not None and fb.id == mem_id and fb.state.value == "active"

        assert rem.search("What is 2 + 2?", scope="repo:web") == []
        hits = rem.search("How do we deploy the frontend?", scope="repo:web")
        assert hits and any("Vercel" in h.text for h in hits)

        ho_save = rem.handoff_save("Deploy check", "Verified Vite build", scope="repo:web", next_steps=["Ship"])
        assert ho_save["checkpoint"]["task"] == "Deploy check"
        ho_res = rem.handoff_resume(scope="repo:web", next_agent="claude-code")
        assert "Deploy check" in ho_res["prompt"]

        # v0.6.0 full remote HTTP parity: get(), get_all(), explain(), timetravel(), export/import, delete()
        fetched = rem.get(mem_id)
        assert fetched is not None and fetched.id == mem_id
        assert rem.get("mem_nonexistent_id") is None
        all_nodes = rem.get_all(scope="repo:web")
        assert any(n.id == mem_id for n in all_nodes)
        plan = rem.explain("deploy frontend", scope="repo:web")
        assert plan["eligible_count"] >= 1
        snap = rem.export_data(scope="repo:web")
        assert any(n["id"] == mem_id for n in snap["nodes"])
        assert rem.delete(mem_id) is True
        assert rem.get(mem_id).state.value == "archived" or all(n.id != mem_id for n in rem.get_all(scope="repo:web"))
    finally:
        srv.shutdown()
        srv.server_close()
        runtime.close()
