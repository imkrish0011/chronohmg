# ChronoHMG (`chronohmg`)

[![CI](https://github.com/imkrish0011/chronohmg/actions/workflows/ci.yml/badge.svg)](https://github.com/imkrish0011/chronohmg/actions/workflows/ci.yml)
[![Version: 0.6.0](https://img.shields.io/badge/version-0.6.0-FF5D1F.svg)](pyproject.toml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-zero%20(stdlib)-brightgreen.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-black.svg)](LICENSE)
[![Typed: PEP 561](https://img.shields.io/badge/typing-PEP%20561-informational.svg)](src/chronohmg/py.typed)

A **zero-dependency, pure-Python** Memory Operating System (**ChronoHMG v0.6.0**) that connects **Codex, Claude Code, Claude Desktop, Cursor, OpenCode, and Google Antigravity** to **one shared, local, git-repo-scoped brain** — so switching agents when tokens run out takes zero copy-paste and zero memory loss.

Backed by SQLite WAL, a tamper-evident SHA-256-chained cold archive, a localhost HTTP + MCP kernel daemon (`chronohmgd`), a zero-CDN live browser console (`/ui`), and deterministic `AGENTS.md` / `.cursor/rules/chronohmg.mdc` mirroring.

---

## Connect Your Brain in 60 Seconds (`v0.4.0`)

```powershell
# 1. Auto-detect installed agents, merge MCP configs safely (with .chronohmg.bak),
#    install Claude Code SessionStart/Stop hooks, sync AGENTS.md + Cursor rules,
#    and run a real MCP stdio smoke test.
chronohmgd connect --repo-dir .

# 2. Verify Python path, daemon health, SQLite WAL, cold archive, and every IDE config.
chronohmgd doctor --repo-dir . --probe-mcp

# 3. Start the shared local memory kernel daemon (or install auto-start service).
chronohmgd serve
# Open http://127.0.0.1:7437/ui  (zero-CDN local Brain Console, dark/light themes)
# Optional auto-start on login (no admin rights required):
chronohmgd service install
```

*(Every command also works as `python -m chronohmg.daemon.cli <cmd>`, which `chronohmgd connect` automatically writes into IDE configs to avoid Windows `PATH` issues.)*

### Switch Agents When Tokens Run Out (Zero Memory Loss)

```powershell
# In Codex (or any CLI/agent) right before hitting token limits:
chronohmgd handoff save `
  --agent-id codex `
  --task "Auth migration" `
  --summary "Migrated middleware to JWT; lint moved to biome" `
  --files "auth.py" "ci.yml" `
  --next "Add refresh token expiry test"

# In Claude Code, OpenCode, Antigravity, or Cursor — resume automatically via MCP
# (`memory_handoff_resume`) or CLI:
chronohmgd handoff resume --next-agent claude-code

# Mirror active high-confidence rules + latest checkpoint into AGENTS.md, CLAUDE.md,
# and .cursor/rules/chronohmg.mdc (strictly idempotent, secret-scanned):
chronohmgd sync --repo-dir .
```

See **[07. Connect Your Brain (`chronohmgd` Daemon, MCP & `/ui`)](docs/07_daemon_and_mcp.md)** for exact OS config paths for all 6 agents, full HTTP/MCP contracts, memory-footprint notes, and troubleshooting.

---

## Why `chronohmg`?

- **One shared brain across 6 coding agents** — `chronohmgd connect` safely merges MCP configs (preserving unrelated keys + writing `.chronohmg.bak`), auto-scopes memory by git remote (`repo:<slug>`), and hands off live task checkpoints between `codex`, `claude-code`, `claude-desktop`, `cursor`, `opencode`, and `antigravity`.
- **Zero external runtime dependencies** — pure Python 3.10+ stdlib (`sqlite3`, `hashlib`, `struct`, `urllib`). Installs in under a second and runs completely offline (including `http://127.0.0.1:7437/ui`).
- **Deadlock-free 5-state lifecycle** — `candidate` → `validated` (Pending Update Buffer) → `active` → `stale` → `archived`. Noisy one-off guesses never overwrite standing truth.
- **Positive-prior Beta confidence (`C = α / (α + β)`)** — diminishing single-event sensitivity resists gaslighting and extractor errors automatically.
- **Scope-aware Table 10 conflict matrix** — `ScopedFork` isolation prevents cross-repo/cross-context leakage; `Replaces` closes `[τ_s, τ_shift)` spans; `untrusted` web/PDF snippets cannot trigger replacements.
- **3-tier CNE gate + submodular knapsack packing** — skips general queries at **0 prompt tokens** and enforces a hard `tokens_used <= B` ceiling with redundancy penalization.
- **Forensic safety & tiny footprint** — pre-ingest secret shield (11 block rules + 3 mask rules + entropy guard) blocks raw keys across HTTP, MCP, hooks, checkpoints, and synced Markdown; bounded event ring buffer, time-travel (`snapshot_at`), surgical taint rollback (`rollback_tainted`), Markov prefetch (`P_trans`), and batched cold-archive compaction (`archive.jsonl`).
- **Pluggable protocols (PEP 561 typed)** — swap in local CPU ONNX embeddings (`FastEmbedAdapter`), Ollama/Gemini/Groq/OpenAI (`OpenAICompatExtractor`, `OpenAICompatEmbedder`, `OpenAICompatConflictJudge`), or `TiktokenCounter` without touching core memory logic.

---

## Installation

```bash
# Core zero-dependency library + chronohmgd daemon (Mode A: HashEmbedder + RuleExtractor + SQLite WAL)
pip install git+https://github.com/imkrish0011/chronohmg.git

# Or from a local checkout for development
pip install -e ".[dev]"

# Optional extras
pip install "chronohmg[embed]"      # Local CPU ONNX BGE-small embeddings (fastembed)
pip install "chronohmg[tiktoken]"   # Exact OpenAI-style tokenizer counts
```

---

## 30-Second Python SDK Quickstart (`v0.6.0`)

Use the high-level **`ChronoMemory`** SDK (Mem0-style CRUD + MemGPT-style self-editing tools + fluent `MemoryBuilder` + `add_many()` + zero-dep framework adapters + full remote daemon HTTP parity), or the lower-level `MemoryOS` kernel directly:

```python
from chronohmg import MemoryBuilder, remember_turns

with MemoryBuilder().local("~/.chronohmg/brain.db").budget(640).scope("repo:app").strict_scope().build() as mem:
    mem.add_many([
        "Always run pytest -q before merging.",
        "Our API uses PostgreSQL in production.",
    ])
    assert mem.search("What is 25 * 4?") == []  # 0-token CNE bypass!
    hits = mem.search("What database do we use?")  # synonym/paraphrase-resilient!
    messages = mem.inject([{"role": "user", "content": "Which test command should I run?"}])
    tools = mem.tools(fmt="openai")  # or fmt="anthropic"
```

Unified CLI works for both memory operations and daemon management:

```powershell
chronohmg up                                 # start localhost daemon + /ui SSE Control Center
chronohmg connect --dry-run                  # preview IDE MCP setup
chronohmg agents                             # list connection status for all 6 agents
chronohmg add "Always run ruff format in CI" --scope repo:app
chronohmg search "What formatter do we use?" --scope repo:app
```

See **[09. High-Level Python SDK (`ChronoMemory`)](docs/09_python_sdk.md)** for `MemoryBuilder`, `MemoryBackend`, `RemoteHTTPBackend`, `LangChainMemoryAdapter`, `LlamaIndexMemoryAdapter`, `make_fastapi_dependency`, `@remember_turns`, `from_ollama`/`from_gemini`/`from_groq`/`from_openai`, `AsyncChronoMemory`, `MemorySession`, `export_data()`/`import_data()`, `explain()`, and `undo_turn()`.

Try the interactive CLI walkthrough right away:

```bash
python -m chronohmg demo
python -m chronohmg --version
chronohmgd --version
```

---

## Verified Benchmark Snapshot (`reports/stress_results.json`)

Executed against real SQLite WAL storage and Mode A `HashEmbedder(256)` (`B = 640`, 60 users, 480 queries):

| System | Truth Acc. | Stale Leak | Noise Res. | Scope Leak | 4-Hop Acc. | CNE Bypass | Tok Savings | Mean / P95 Lat. |
|--------|-----------:|-----------:|-----------:|-----------:|-----------:|-----------:|------------:|----------------:|
| **ChronoHMG** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **100.0%** | **100.0%** | **68.06%** | **1.263 / 3.527 ms** |
| Naive Overwrite | 40.0% | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | -7.13% | 0.654 / 1.415 ms |
| Recency RAG | 80.0% | 20.0% | 0.0% | 100.0% | 0.0% | 0.0% | -0.71% | 0.714 / 1.512 ms |
| Flat RAG | 80.0% | 20.0% | 0.0% | 100.0% | 0.0% | 0.0% | 0.00% | 0.723 / 1.484 ms |

Additional stress suites (`v0.2.0`): **95.2%** hot-RAM reduction at 5,000 turns (`240` vs `5,000`, **`38.84 ms` vs `85.00 ms` uncompacted — `2.19×` faster, `8.9×` faster than `v0.1.0`**; Theorem 10.10 bit-equal at all 4 checkpoints), **100%** truth accuracy under 20% extractor noise (`95%` at 30%), **22.47×** faster surgical taint rollback (`1.518 ms` vs `34.105 ms` clean replay), and **+40.0 pts** submodular distinct-rule retention under paraphrase flooding. See [Testing & Benchmarks](docs/06_testing_and_benchmarks.md) and [ChronoArena](docs/08_chronoarena.md) for full details and honest caveats.

---

## Documentation Hub

| Guide | What You Will Learn |
|-------|---------------------|
| **[docs/README.md](docs/README.md)** | Reading map for beginners, contributors, and researchers |
| **[01. Architecture](docs/01_architecture.md)** | Layered design, write/read pipelines, SQLite schema (6 tables), cold archive |
| **[02. Module Guide](docs/02_module_guide.md)** | **File-by-file map** explaining which exact file, class, and function does what |
| **[03. API Reference](docs/03_api_reference.md)** | Every public class, method, parameter, default hyperparameter, enum, and error |
| **[04. Usage & Recipes](docs/04_usage_and_recipes.md)** | End-to-end recipes: scopes, Ollama/Gemini/Groq, FastEmbed, rollback, CLI, FAQ |
| **[05. Math & Algorithms](docs/05_math_and_algorithms.md)** | Paper equations (Eq. 21–41), Table 10, Theorem 10.10 → exact source functions |
| **[06. Testing & Benchmarks](docs/06_testing_and_benchmarks.md)** | Test pyramid, 9 fuzz invariants, bugs caught & fixed, reproducing all 5 suites |
| **[07. Connect Your Brain (`chronohmgd`)](docs/07_daemon_and_mcp.md)** | Connected brain guide: `connect`, `doctor`, `service`, `/ui`, `handoff`, `sync`, 6 agent paths |
| **[08. ChronoArena](docs/08_chronoarena.md)** | Head-to-head benchmark harness with 6 red-team attack suites & honest rival skipping |
| **[examples/](examples/)** | Runnable scripts for quickstart, multi-scope coding agents, rollback, and LLMs |
| **[16-Page B&W Report (PDF)](docs/ChronoHMG_Library_Build_and_Test_Report_BW.pdf)** | Printable build & verification edition (v0.1.0 baseline report with grayscale charts) |

---

## Optional LLM & Embedding Adapters

```python
from chronohmg import MemoryOS
from chronohmg.adapters import (
    FastEmbedAdapter,
    OpenAICompatClient,
    OpenAICompatConflictJudge,
    OpenAICompatExtractor,
)

# Local Ollama (zero extra packages!) — also works with Gemini, Groq, or OpenAI
llm = OpenAICompatClient(base_url="http://127.0.0.1:11434/v1", api_key="ollama", model="qwen2.5:3b")

with MemoryOS(
    db_path="brain.db",
    embedder=FastEmbedAdapter("BAAI/bge-small-en-v1.5", dim=384),  # needs [embed]
    extractor=OpenAICompatExtractor(llm),
    conflict_judge=OpenAICompatConflictJudge(llm),
) as mem:
    mem.ingest("The Delhi office commute was rough.", turn_id="t1", scope="personal")
```

---

## Community & License

- [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- Released under the [MIT License](LICENSE) — © 2026 Krish Sharma.
