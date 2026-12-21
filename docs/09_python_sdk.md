# 09. High-Level Python SDK (`ChronoMemory` — `v0.5.0`)

`ChronoMemory` is ChronoHMG's developer-facing Python SDK — designed for drop-in **Mem0-style simplicity** and **MemGPT/Letta-style self-editing agent tools**, while keeping **zero mandatory runtime dependencies** and every ChronoHMG advantage underneath:

- **Zero-token CNE bypass** (`0` prompt tokens on general/math queries)
- **Beta confidence evolution** (`C = α / (α + β)`) with trust tiers (`explicit`, `confirmed`, `inferred`, `untrusted`)
- **Hard knapsack token-budget ceilings** (`tokens_used <= budget`)
- **Pre-ingest secret blocking** (never writes API keys to SQLite, exports, or HTTP responses)
- **Surgical taint rollback** (`undo_turn()`, 22× faster than full replay) & time-travel (`timetravel(tau)`)
- **Portable SHA-256-verified cold archive** + JSON `export_data()` / `import_data()`

---

## Quickstart (30 Seconds)

```python
from chronohmg import ChronoMemory

with ChronoMemory.local("~/.chronohmg/brain.db", budget=640) as mem:
    # Accepts plain strings OR OpenAI-style chat message lists
    mem.add(
        "Always run pytest -q before merging. Our docs run at chronohmg.justkrish.me.",
        user_id="alice",
        turn_id="t1",
    )

    # Trivial query -> CNE gate skips at 0 tokens (returns [])
    assert mem.search("What is 25 * 4?", user_id="alice") == []

    # Project query -> hybrid vector + exact-lexical ranked MemoryHit list
    for hit in mem.search("What URL and test command do I use?", user_id="alice"):
        print(hit.id, hit.confidence, hit.text)

    # Drop-in prompt injection (untouched when CNE bypasses!)
    messages = mem.inject(
        [{"role": "user", "content": "Which test command should I run?"}],
        user_id="alice",
    )
```

---

## One-Line Modes & Provider Presets

```python
ChronoMemory()                                # In-memory, pure stdlib (default)
ChronoMemory.local("~/.chronohmg/brain.db")   # Persistent SQLite WAL + archive.jsonl
ChronoMemory.remote("http://127.0.0.1:7437")  # Live shared chronohmgd daemon over HTTP
ChronoMemory.from_ollama("qwen2.5:3b")        # Local LLM extractor + nomic-embed-text
ChronoMemory.from_gemini()                    # Uses GEMINI_API_KEY
ChronoMemory.from_groq()                      # Uses GROQ_API_KEY
ChronoMemory.from_openai()                    # Uses OPENAI_API_KEY
```

---

## MemGPT / Letta-Style Self-Editing Agent Tools

```python
from chronohmg import ChronoMemory

mem = ChronoMemory.local()
tools = mem.tools(fmt="openai")      # or fmt="anthropic"

# Inside your LLM tool-calling loop:
result = mem.execute_tool(tool_name, tool_args, user_id="alice")
```

Exposed tools (`8`): `memory_search`, `memory_save`, `memory_update`, `memory_forget`, `memory_feedback`, `memory_history`, `memory_undo_turn`, `memory_stats`.

---

## Async Support (`FastAPI`, `LangGraph`, `Starlette`)

```python
async with ChronoMemory.local().as_async() as mem:
    await mem.add("Always use ruff format.", user_id="alice")
    hits = await mem.search("Which formatter?", user_id="alice")
```

---

## Why Choose `ChronoMemory` Over Flat Memory SDKs?

| Capability | `ChronoMemory` (`chronohmg`) | Typical flat memory library |
|------------|------------------------------|-----------------------------|
| Zero external runtime deps | **Yes** (pure Python stdlib) | Usually requires Qdrant/Chroma/Pinecone/SDKs |
| `0`-token skip gate on trivia | **Yes** (`CNE_BYPASS`) | Runs vector lookup on every turn |
| Hard token-budget ceiling | **Yes** (knapsack packing) | Top-K truncation only |
| Pre-ingest secret blocker | **Yes** (blocks before disk) | Rarely built-in |
| Poison-turn rollback | **Yes** (`undo_turn()`, ~1.5 ms) | Manual delete/replay |
| Time-travel snapshots | **Yes** (`timetravel(tau)`) | Rare |
| Shared multi-IDE MCP daemon | **Yes** (`chronohmgd` + `/ui`) | Separate product |
| Explain recall plan | **Yes** (`explain(query)`) | Opaque |
