# `chronohmg` Documentation Hub

Welcome to the complete technical documentation for **`chronohmg` v0.2.0** — a zero-dependency, pure-Python implementation of the **ChronoHMG** Memory Operating System.

## Reading Map (Choose Your Path)

| Who You Are | Start Here | Next |
|-------------|------------|------|
| **New User** (want to use `chronohmg` fast) | [04. Usage & Recipes](04_usage_and_recipes.md) | [examples/](../examples/) → [03. API Reference](03_api_reference.md) |
| **Developer / Contributor** (want to know which file does what) | [02. Module Guide](02_module_guide.md) | [01. Architecture](01_architecture.md) → [CONTRIBUTING.md](../CONTRIBUTING.md) |
| **Researcher / Viva Examiner** (tracing paper equations & proof) | [05. Math & Algorithms](05_math_and_algorithms.md) | [06. Testing & Benchmarks](06_testing_and_benchmarks.md) |
| **Print Reader** (offline B&W overview of v0.1.0 build) | [16-Page B&W Report (PDF)](ChronoHMG_Library_Build_and_Test_Report_BW.pdf) | *(Baseline v0.1.0 edition; Markdown docs cover v0.2.0)* |

## Complete Documentation Index

1. **[01_architecture.md](01_architecture.md)** — High-level system architecture, Mermaid diagrams, write/read pipelines, SQLite WAL schema (6 tables), cold-archive format, and thread-safety / crash-safety model.
2. **[02_module_guide.md](02_module_guide.md)** — **Every single file in the repository explained**: all 17 source modules (`4,145` lines), 8 test modules, `benchmarks/stress_suite.py`, packaging metadata, and CI files — answering *"which code is for what?"*
3. **[03_api_reference.md](03_api_reference.md)** — Complete public API reference: exact method signatures, return dataclasses, all `ChronoConfig` hyperparameters & defaults, enums, exceptions, protocols, adapters, and pure helper modules.
4. **[04_usage_and_recipes.md](04_usage_and_recipes.md)** — Practical copy-paste guides: zero-dep quickstart, multi-scope coding agents, local Ollama / Gemini / Groq LLM extraction, `FastEmbedAdapter` ONNX CPU setup, time-travel, taint rollback, cold compaction, custom protocols, CLI reference, and troubleshooting FAQ.
5. **[05_math_and_algorithms.md](05_math_and_algorithms.md)** — Formal mapping from the *ChronoHMG* v2 research paper (Eq. 21–41, Definitions, Table 10, Theorems 10.5–10.14) to exact Python functions and test checks.
6. **[06_testing_and_benchmarks.md](06_testing_and_benchmarks.md)** — Verification pyramid, all test files, the 9 formal fuzz invariants, bugs caught and fixed, full 5-suite benchmark tables, **v0.2.0 batch-read latency measurements**, and reproduction commands.
7. **[07_daemon_and_mcp.md](07_daemon_and_mcp.md)** — Stage 2 **`chronohmgd`** daemon: localhost HTTP API, MCP JSON-RPC 2.0 server (Claude Desktop, Cursor, Antigravity, OpenCode), and live `htop`-style terminal dashboard (`chronohmgd top`).
