# Changelog

All notable changes to **`chronohmg`** are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-20

### Added
- **Stage 2 — `chronohmgd` Local Memory Kernel Daemon** (`src/chronohmg/daemon/`, zero extra runtime deps):
  - **HTTP JSON API** (`serve`): thread-safe `ThreadingHTTPServer` bound to `127.0.0.1:7437` exposing `/health`, `/v1/stats`, `/v1/scopes`, `/v1/events`, `/v1/ingest`, `/v1/recall`, `/v1/feedback`, `/v1/replace`, `/v1/rollback`, `/v1/blame/<id>`, `/v1/timetravel`, `/v1/compact`, and `/v1/verify-archive`.
  - **Security defaults**: refuses non-loopback bind without `auth_token`, constant-time Bearer token checks (`hmac.compare_digest`), `1 MiB` request cap (`413`), per-agent rate limit (`60/min`, `429`), and secret-rule-only `400` errors.
  - **MCP JSON-RPC 2.0 stdio server** (`mcp`): 7 tools (`memory_recall`, `memory_ingest`, `memory_feedback`, `memory_blame`, `memory_timetravel`, `memory_rollback`, `memory_stats`) + 2 resources (`chronohmg://stats`, `chronohmg://scopes`) supporting both live daemon HTTP proxy and embedded SQLite WAL fallback.
  - **Live `htop`-style terminal dashboard** (`top`): pure ASCII/ANSI cross-platform monitor showing Hot RAM vs Cold Archive bars, CNE bypass rate, token-budget fill, prefetch hits, `ScopedFork` namespaces, and live kernel events (`--once` supported).
  - **IDE config generator** (`init-config`): emits ready-to-paste MCP configs for Claude Desktop, Cursor, Google Antigravity, and OpenCode.
  - **Automated Release workflow**: `.github/workflows/release.yml` publishes `.whl`, `.tar.gz`, and `SHA256SUMS.txt` on every `v*` Git tag.
  - **Daemon docs & integration tests**: `docs/07_daemon_and_mcp.md` and `tests/test_daemon.py`.

### Changed
- Migrated `pyproject.toml` to PEP 639 (`license = "MIT"`, `license-files = ["LICENSE"]`), eliminating `setuptools` deprecation warnings, and added the `chronohmgd` console script entrypoint.

## [0.2.0] - 2026-12-20

### Added
- **Batch SQLite graph reads:** `HMGStore.get_nodes_batch()` and `HMGStore.incident_edges_batch()` (chunked safely under SQLite's 999 bind-parameter limit) eliminate N+1 reads inside `MemoryOS.recall()` BFS traversal and candidate scoring.
- **Fast C-backed dot products & incremental submodular knapsack:** Switched `encoding.cosine_unit()` to `math.sumprod` (Python 3.12+) / `sum(map(operator.mul, ...))` (Python 3.10–3.11) and cached incremental `max_dup_sim` inside `math_ops.chain_aware_knapsack()`, cutting profiled 500-turn `recall()` from `657 ms` to `23.6 ms` median (**`27.8×` faster**) with zero external dependencies.
- **PEP 561 typing marker:** Added `src/chronohmg/py.typed` and declared `[tool.setuptools.package-data]` so `mypy` and `pyright` consumers get full typed support.
- **Library-safe logging:** Registered `logging.NullHandler()` on the `chronohmg` logger following Python logging best practices.
- **Complete public docstrings:** Reached **100% docstring coverage** across every module, public class, and public function/method (enforced automatically by `tests/test_api_quality.py`).
- **Adapter hardening:** Added retry with exponential backoff for HTTP `429`/`5xx`, markdown ```` ```json ```` fence stripping, structured error wrapping into `ChronoHMGError`, and embedding dimension checks in `OpenAICompatClient` / `OpenAICompatEmbedder` / `FastEmbedAdapter`.
- **CLI polish:** Added `chronohmg --version` and graceful `ChronoHMGError` reporting (clean stderr + exit code `2`).
- **Full repository documentation & community kit:** Modular guides under `docs/` (`01_architecture.md` through `06_testing_and_benchmarks.md`), runnable examples in `examples/`, GitHub Actions CI workflow (`.github/workflows/ci.yml`), `CONTRIBUTING.md`, `SECURITY.md`, and `CODE_OF_CONDUCT.md`.
- **Representation helpers:** Added `__repr__` to `MemoryOS` and `HMGStore`.
- **Quality contract tests:** Added `tests/test_api_quality.py` covering docstrings, `py.typed`, version sync, batched queries (>900 IDs), XML escaping, CLI `--version`, and mocked adapter retries/fence-stripping.

### Fixed
- **XML escaping bug in `MemoryOS.recall(fmt="xml")`:** Properly escapes XML attribute values and proposition text containing `<`, `>`, `&`, or quotes using `html.escape`.
- **Dead DB lookup loop in `recall()`:** Removed an unused `lines` formatting loop that ran extra `get_node(replaces_prev_id)` queries on every recall.
- **Consistent store defaults:** Updated `HMGStore.__init__` default `embed_model_id`/`embed_dim` from `128` to `256` to match `ChronoConfig`.
- **Documentation class-name mismatch:** Corrected README references from `FastEmbedder` / `OpenAICompatLLM` to the actual exported classes `FastEmbedAdapter`, `OpenAICompatClient`, `OpenAICompatEmbedder`, `OpenAICompatExtractor`, and `OpenAICompatConflictJudge`.

## [0.1.0] - 2026-12-20

### Added
- Initial zero-dependency pure-Python implementation of **ChronoHMG** (`MemoryOS`, `ChronoConfig`, 17 modules, 3,828 lines).
- SQLite WAL graph store (`6` tables) + crash-safe SHA-256-chained JSONL cold archive (`archive.jsonl`) with batched `fsync()`.
- 5-state deadlock-free lifecycle (`candidate`, `validated`, `active`, `stale`, `archived`), positive-prior Beta confidence, local saturating centrality, and Table 10 scope-aware conflict matrix (`ScopedFork`, `Replaces`, `Contradicts`, `Corroborate`, `Coexist`).
- 3-tier CNE gate (`0`-token general-query bypass), bounded `h`-hop retrieval, chain-aware + submodular 0/1 Knapsack packing, Markov prefetch (`P_trans`), surgical taint rollback (`rollback_tainted`), time-travel (`snapshot_at`), provenance (`blame`), and pre-ingest secret redaction.
- 7-file pytest suite (`43` tests), 5-suite stress benchmark harness, 16-page pure B&W build & verification PDF report, and pure-Python wheel packaging.
