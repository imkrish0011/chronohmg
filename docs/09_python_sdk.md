# 09. High-Level Python SDK (`ChronoMemory` — `v0.7.5`)

`ChronoMemory` is ChronoHMG's developer-facing Python SDK — designed for drop-in **Mem0-style simplicity**, **MemGPT/Letta-style self-editing agent tools**, fluent **`MemoryBuilder`** configuration, pluggable **`MemoryBackend`** storage, **zero-dependency framework adapters**, and **full remote HTTP parity** with `chronohmgd`.

Core properties (zero mandatory runtime dependencies):

- **Zero-token CNE bypass** (`0` prompt tokens on general/math queries)
- **Additive synonym/stemming resilience** in `HashEmbedder` (preserving `hash:sha256-123gram:256` compatibility)
- **Beta confidence evolution** (`C = α / (α + β)`) with trust tiers (`explicit`, `confirmed`, `inferred`, `untrusted`)
- **Hard knapsack token-budget ceilings** (`tokens_used <= budget`)
- **Pre-ingest secret blocking** (never writes API keys to SQLite, exports, or HTTP responses)
- **Surgical taint rollback** (`undo_turn()`) & time-travel (`timetravel(tau)`)
- **Portable SHA-256-verified cold archive** + JSON `export_data()` / `import_data()`

---

## Quickstart (30 Seconds)

```python
from chronohmg import ChronoMemory

with ChronoMemory.local("~/.chronohmg/brain.db", budget=640) as mem:
    # Single string, OpenAI chat message list, or batch add_many()
    mem.add_many([
        "Always run pytest -q before merging.",
        "Our production database is PostgreSQL.",
    ], user_id="alice")

    # Trivial query -> CNE gate skips at 0 tokens (returns [])
    assert mem.search("What is 25 * 4?", user_id="alice") == []

    # Synonym/paraphrase query -> hybrid vector + exact-lexical MemoryHit list
    for hit in mem.search("What db do we use in production?", user_id="alice"):
        print(hit.id, hit.confidence, hit.text)

    # Drop-in prompt injection (untouched when CNE bypasses!)
    messages = mem.inject(
        [{"role": "user", "content": "Which test command should I run?"}],
        user_id="alice",
    )
```

---

## Fluent Builder (`MemoryBuilder`) & Pluggable Backends

```python
from chronohmg import MemoryBuilder

mem = (
    MemoryBuilder()
    .local("~/.chronohmg/brain.db")
    .budget(512)
    .scope("repo:billing")
    .strict_scope(True)
    .vector_pack("int8")
    .submodular(True)
    .build()
)
```

You can also connect over HTTP with full parity (`get`, `get_all`, `delete`, `delete_all`, `explain`, `timetravel`, `export_data`, `import_data`, and hybrid-scored `search`):

```python
rem = MemoryBuilder().remote("http://127.0.0.1:7437", agent_id="my-app").scope("repo:billing").build()
```

Or inject any custom backend implementing the `MemoryBackend` protocol via `.backend(my_backend)` or `ChronoMemory(backend=my_backend)`.

---

## Zero-Dependency Framework Helpers (`chronohmg.integrations`)

All adapters are duck-typed and import zero third-party packages:

- **`LangChainMemoryAdapter(mem, user_id="alice")`** — exposes `memory_variables`, `load_memory_variables()`, `save_context()`, and `clear()`.
- **`LlamaIndexMemoryAdapter(mem, user_id="alice")`** — exposes `get()`, `get_all()`, `put()`, `set()`, and `reset()`.
- **`make_fastapi_dependency(factory_or_client)`** & **`make_async_fastapi_dependency(...)`** — FastAPI `Depends(...)` generators.
- **`@remember_turns(mem, user_id="alice", query_arg="prompt", inject_kwarg="memory")`** — works on both sync and async functions.

---

## One-Line Modes & Provider Presets

```python
ChronoMemory()                                # In-memory, pure stdlib (default)
ChronoMemory.local("~/.chronohmg/brain.db")   # Persistent SQLite WAL + archive.jsonl
ChronoMemory.remote("http://127.0.0.1:7437")  # Full-parity live chronohmgd daemon over HTTP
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
result = mem.execute_tool(tool_name, tool_args, user_id="alice")
```

Exposed tools (`8`): `memory_search`, `memory_save`, `memory_update`, `memory_forget`, `memory_feedback`, `memory_history`, `memory_undo_turn`, `memory_stats`.

---

## Async Support (`FastAPI`, `LangGraph`, `Starlette`)

```python
async with MemoryBuilder().in_memory().build_async() as mem:
    await mem.add_many(["Always use ruff format.", "Backend runs on FastAPI."], user_id="alice")
    hits = await mem.search("Which formatter?", user_id="alice")
    await mem.delete_all(user_id="alice", confirm=True)
```

---

## Unified `chronohmg` CLI (`v0.6.0+`)

One CLI handles both SDK memory operations and `chronohmgd` daemon control:

```powershell
chronohmg up                       # alias for: chronohmg serve
chronohmg connect --dry-run        # preview IDE MCP config merge
chronohmg disconnect --dry-run     # preview safe removal (keeps .chronohmg.bak)
chronohmg agents                   # show connection status across all 6 coding agents
chronohmg add "Always run pytest" --scope repo:app
chronohmg search "test runner" --scope repo:app --json
chronohmg export --scope repo:app -o backup.json
```

---

## Why Choose `ChronoMemory` Over Flat Memory SDKs?

| Capability | `ChronoMemory` (`chronohmg`) | Typical flat memory library |
|------------|------------------------------|-----------------------------|
| Zero external runtime deps | **Yes** (pure Python stdlib) | Usually requires Qdrant/Chroma/Pinecone/SDKs |
| `0`-token skip gate on trivia | **Yes** (`CNE_BYPASS`) | Runs vector lookup on every turn |
| Hard token-budget ceiling | **Yes** (knapsack packing) | Top-K truncation only |
| Pre-ingest secret blocker | **Yes** (blocks before disk) | Rarely built-in |
| Poison-turn rollback | **Yes** (`undo_turn()`) | Manual delete/replay |
| Time-travel snapshots | **Yes** (`timetravel(tau)`) | Rare |
| Shared multi-IDE MCP daemon | **Yes** (`chronohmgd` + `/ui` SSE) | Separate product |
| Explain recall plan | **Yes** (`explain(query)`) | Opaque |
| Full local ↔ HTTP parity | **Yes** (`LocalMemoryBackend` / `RemoteHTTPBackend`) | Often split APIs |
