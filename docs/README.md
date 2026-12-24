# `chronohmg` Documentation Hub

Welcome to the complete technical documentation for **`chronohmg` v0.7.5** — a zero-dependency, pure-Python implementation of the **ChronoHMG** Memory Operating System, Connected Brain daemon, MCP bridge, and reproducible evaluation suite.

## Reading Map (Choose Your Path)

| Who You Are | Start Here | Next |
|-------------|------------|------|
| **New User** (want to use `chronohmg` fast) | [../README.md](../README.md) → [09. Python SDK](09_python_sdk.md) | [04. Usage & Recipes](04_usage_and_recipes.md) → [03. API Reference](03_api_reference.md) |
| **Developer / Contributor** (want to know which file does what) | [02. Module Guide](02_module_guide.md) | [01. Architecture](01_architecture.md) → [CONTRIBUTING.md](../CONTRIBUTING.md) |
| **Researcher / Viva Examiner** (tracing paper equations, ablations & failures) | [05. Math & Algorithms](05_math_and_algorithms.md) | [08. ChronoArena](08_chronoarena.md) → [06. Testing & Benchmarks](06_testing_and_benchmarks.md) |
| **Live Demo / Control Center** (Time-Travel `τ` slider & rollback diff) | [07. Daemon & MCP](07_daemon_and_mcp.md) | Open `http://127.0.0.1:7437/ui` → **Time-Travel** (`6`) |
| **Print Reader** (offline B&W baseline overview) | [16-Page B&W Report (PDF)](ChronoHMG_Library_Build_and_Test_Report_BW.pdf) | *(Baseline v0.1.0 edition; Markdown docs cover v0.7.5)* |

## Complete Documentation Index

1. **[01_architecture.md](01_architecture.md)** — High-level system architecture, Mermaid diagrams, write/read pipelines, SQLite WAL schema, cold-archive format, and thread-safety / crash-safety model.
2. **[02_module_guide.md](02_module_guide.md)** — File-by-file guide to the kernel modules, tests, benchmarks, packaging metadata, and CI files.
3. **[03_api_reference.md](03_api_reference.md)** — Complete public API reference: method signatures, return dataclasses, `ChronoConfig` hyperparameters, enums, exceptions, protocols, and adapters.
4. **[04_usage_and_recipes.md](04_usage_and_recipes.md)** — Practical copy-paste guides: zero-dep quickstart, multi-scope coding agents, Ollama / Gemini / Groq LLM extraction, `FastEmbedAdapter`, time-travel, taint rollback, cold compaction, and CLI reference.
5. **[05_math_and_algorithms.md](05_math_and_algorithms.md)** — Formal mapping from the *ChronoHMG* v2 research paper (Eq. 21–41, Table 10, Theorems 10.5–10.14) to exact Python functions and tests.
6. **[06_testing_and_benchmarks.md](06_testing_and_benchmarks.md)** — Verification pyramid, formal fuzz invariants, benchmark history, ablation study, constraint evaluation (clean + messy synthetic), and reproduction commands.
7. **[07_daemon_and_mcp.md](07_daemon_and_mcp.md)** — **`chronohmgd`** daemon: localhost HTTP API, owner-only token security, MCP JSON-RPC 2.0 server, Control Center `/ui` (including Time-Travel & Rollback Diff), and terminal dashboard (`top`).
8. **[08_chronoarena.md](08_chronoarena.md)** — **ChronoArena** benchmark & 6-suite adversarial red-team harness, real LoCoMo/LongMemEval loaders, optional `Mem0` / `Graphiti/Zep` adapters, LLM judge wiring, and latest ablation table.
9. **[09_python_sdk.md](09_python_sdk.md)** — High-level `ChronoMemory`, `AsyncChronoMemory`, `MemoryBuilder`, `MemorySession`, and OpenAI/Anthropic tool-calling integration guide.

## Evaluation Reports & Reproducible Scripts

- **[reports/ablation_report.md](../reports/ablation_report.md)** — Single-mechanism ablation table (`benchmarks/ablation.py`).
- **[reports/chronoarena/chronoarena_forensics.md](../reports/chronoarena/chronoarena_forensics.md)** — Per-query ChronoArena scoreboard and failure forensics (`python -m chronoarena run --offline`).
- **[reports/constraint_eval_report.md](../reports/constraint_eval_report.md)** — Precision / Recall / FPR / F1 & error analysis on clean and messy synthetic constraint suites (`benchmarks/eval_constraints.py`).
- **[benchmarks/run_real_benchmarks.py](../benchmarks/run_real_benchmarks.py)** — Ready-to-run wrapper for real downloaded LoCoMo/LongMemEval corpora, rivals (`mem0ai`, `graphiti-core`/`zep-python`), dense embedders (`fastembed`, `sentence-transformers`), and LLM-judged mode.
