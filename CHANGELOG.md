# Changelog

All notable changes to **`chronohmg`** are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.5] - 2026-12-24

### Added
- **Active transition canonicalization (`encoding.py`, `config.py`, `mos.py`)**: Added grammar-driven `canonicalize_active_transition()` gated by `ChronoConfig.canonicalize_active_transitions` (default `True`) so superseding memories project current-state clauses during prompt serialization while keeping verbatim raw text stored in SQLite for provenance and auditing. Fixed all 5 stale-value failures on ChronoArena `builtin-locomo-style` and `builtin-longmemeval-style` slices (`82.1%` → **`96.4%`**, `27/28`; `100.0%` on both builtin suites).
- **Ablation & embedder comparison (`benchmarks/ablation.py`)**: Single-command ablation toggling off Beta confidence, CNE bypass, conflict detection, submodular knapsack, active transition canonicalization, and scoped forks one at a time, plus honest auto-detection (`SKIPPED (not installed)` when absent) for `fastembed` and `sentence-transformers`. Generates `reports/ablation_report.md` and `reports/ablation_results.json`.
- **Real public benchmark wrapper (`benchmarks/run_real_benchmarks.py`)**: Environment checker (`--check`) and runner wrapping `chronoarena` for official downloaded LoCoMo/LongMemEval corpora, optional rivals (`mem0ai`, `graphiti-core`/`zep-python`), dense embedders, and OpenAI-compatible LLM judging with zero fabricated scores.
- **Messy coding-session constraint evaluation (`benchmarks/eval_constraints.py`, `tests/fixtures/constraint_holdout_messy.json`)**: Adds 36 honestly labeled synthetic messy utterances (typos, Hinglish code-switching, debugging turns, narrative traps) plus optional `--real-dir <path>` scanning for anonymized `.jsonl` coding-agent transcripts, reporting Precision, Recall, FPR, F1, and exact FP/FN failure modes (`reports/constraint_eval_report.md`).
- **Interactive Time-Travel & Rollback Diff view in `/ui` (`web_ui.py`)**: Added the **Time-Travel** view (keyboard shortcut `6`) with a logical-clock `τ` slider (`GET /v1/timetravel`), clickable event ticks, **Load Demo Scenario** button, two-column **Purged (tainted)** vs. **Restored (prior truth)** dry-run diff + **Confirm Rollback** (`POST /v1/rollback`), and clickable **Provenance & Conflict Chain** inspector (`GET /v1/blame/<id>`).
- **Opt-in semantic constraint detection (`constraints.py`, `defaults.py`, `daemon/harvester.py`)**: Added `detect_constraint_semantic()` and `semantic_client_from_env()` gated strictly behind `CHRONOHMG_SEMANTIC_CONSTRAINTS=llm` (off by default, secret-redacted before sending, bounded call budget via `_BudgetedClient`, zero network calls unless explicitly enabled). Includes 40 unseen evaluation sentences (`tests/fixtures/constraint_unseen_40.json`) and switch tests (`tests/test_semantic_switch.py`).

### Fixed
- **Loopback-only exposure**: Removed the `0.0.0.0` proxy (`server.mjs` and `package.json`) so nothing in the repository exposes `chronohmgd` beyond loopback.
- **HTTP `401`/`403` socket reset race (`daemon/http_server.py`)**: Drain bounded unread `POST` bodies before closing connections on unauthorized/forbidden responses so clients receive clean HTTP status codes instead of `ConnectionResetError`.
- **Unlabelled file+line diagnoses & scope guard (`daemon/harvester.py`)**: Preserve assistant findings naming a file and line (e.g., `"auth.py line 88 compares expiry in local time instead of UTC."`) in resume briefs, and reject mismatched explicit hook scopes (`scope_mismatch`).
- **Typing & lint hardening (`daemon/mcp_server.py`, `daemon/http_server.py`, `cli.py`, `daemon/cli.py`, `integrations.py`, `daemon/clients.py`, `mos.py`, `demo_ui.py`, `encoding.py`, `config.py`, `async_client.py`, `benchmarks/`)**: Added runtime argument validators and `dict[str, Any]` annotations in the MCP server, split reused result variables, fixed factory/annotation typing, bound loop variables in `benchmarks/stress_suite.py`, added `strict=` to `zip()` calls, and cleaned imports and benchmark script entry points.
- **Control Center documentation & UI polish**: Bumped package, UI, and documentation references to `v0.7.5`; updated `README.md`, `SECURITY.md`, `docs/`, and sidebar shortcut hint to `1–6`.

## [0.7.0] - 2026-12-22

### Added
- **Phase 1 — Daemon security lockdown**: Auto-generated 256-bit bearer token persisted in `<db_parent>/daemon.token` (owner-only NTFS ACL on Windows / `0600` on POSIX), minimal `/health` response (no `db_path`), loopback `Host` allowlist (DNS rebinding guard), foreign/`null` `Origin` and `Sec-Fetch-Site: cross-site` rejection, `OPTIONS` rejected without CORS, `Content-Type: application/json` required on writes, `HttpOnly; SameSite=Strict` derived session cookie + `X-ChronoHMG-UI: 1` for `/ui` writes, HTTP `source_tier` capped to `inferred`/`untrusted`, and explicit untrusted-data boundary delimiters (`BEGIN_CHRONOHMG_DATA` / `END_CHRONOHMG_DATA`) in recall, handoff, and `AGENTS.md`.
- **Phase 2 — Zero-token automatic handoff**: Deterministic transcript + `git status --short` / `git diff --stat` harvester (`chronohmg.daemon.harvester`) with inline secret redaction, incremental idempotent `session_cursors`, separate `session_checkpoints` table (never hidden by confidence gates), fixed-section budgeted resume brief with `[src:<agent> · <age>]`, all 5 verified Claude Code hooks (`SessionStart`, `UserPromptSubmit`, `PreCompact`, `Stop`, `StopFailure`), and read-only auto-discovery adapters for Claude Code, Codex, OpenCode, Cursor, and Antigravity.
- **Phase 3 — General rule extraction & SQLite FTS5 hybrid recall**: Upgraded `RuleExtractor` for negative constraints, file+line findings, next-step sentences, Hinglish SOV rules, and repo package manager/tooling cues while excluding narrative past-tense `"never"`. Added optional SQLite FTS5 (`porter unicode61`) with graceful fallback fused into `MemoryOS.recall()`, honest Stop hook stored vs. dropped counts, and a 55-example labeled eval set (`tests/fixtures/extraction_eval.json`).
- **Phase 4 — Guided UX & `/ui` task card**: Added `chronohmg setup`, `chronohmg switch <agent>`, `auth_token` diagnostics + `--plain` fallback in `doctor`, `MemoryOS.restore()` + `POST /v1/nodes/restore`, upgraded `/ui` around **"Where did I leave off?"** with inline Memory Edit / Delete / Undo, and rewritten `README.md` with honest agent support matrix and migration guide.

### Breaking Changes (v0.6.0 -> v0.7.0)
- `chronohmgd serve` now **always** requires authentication on all endpoints except minimal `GET /health` and `GET /` / `GET /ui`. Existing scripts calling `/v1/*` directly must send `Authorization: Bearer $(cat ~/.chronohmg/daemon.token)` and `Content-Type: application/json` on `POST` writes, using a loopback `Host` header.
- HTTP callers to `/v1/ingest`, `/v1/handoff`, and `/v1/import` can no longer self-grant `explicit` or `confirmed` trust; writes are capped to `inferred`/`untrusted` and must be corroborated via feedback or entered locally.

## [0.6.0] - 2026-12-22

### Added
- **Daemon persistence & real-time SSE (`/v1/stream`)**: Added additive SQLite tables (`daemon_counters`, `daemon_agents`, `handoff_history`) backward-compatible with `v0.5.0` databases so CNE bypass rate, per-agent read/write telemetry, `last_seen_ts`, and cross-agent handoff timelines survive daemon restarts.
- **Control Center `/ui` upgrades**: Replaced polling-only refresh with live `fetch()` + `ReadableStream` SSE updates (keeping Bearer tokens out of URLs with automatic 4.5 s fallback polling), fixed `.conf-fill` bar visibility (`display: block`), added clean activity badges, added a cross-agent handoff timeline strip, and added a **Connections** view with safe one-click Preview / Connect / Disconnect backed by `/v1/clients*`.
- **Safe client disconnect (`chronohmgd disconnect` / `disconnect_clients`)**: Removes only ChronoHMG MCP entries (and ChronoHMG Claude Code hooks) after writing `.chronohmg.bak` backups; never overwrites corrupt JSON or unrelated servers. Also added `chronohmgd agents`.
- **Unified `chronohmg` CLI**: Added SDK memory verbs (`add`, `search`, `recall`, `list`, `forget`, `history`, `explain`, `export`, `import`) plus direct forwarding of daemon verbs (`serve`/`up`, `ping`, `connect`, `disconnect`, `agents`, `doctor`, `ui`, `top`, `sync`, `handoff`, `service`, `init-config`, `mcp`, `hook`) while preserving every existing `v0.5.0` command.
- **Full remote HTTP SDK parity & pluggable backends**: Added `MemoryBackend` protocol, `LocalMemoryBackend`, and `RemoteHTTPBackend` plus `/v1/nodes*`, `/v1/explain`, `/v1/export`, `/v1/import` daemon endpoints so `ChronoMemory` and `AsyncChronoMemory` support `get`, `get_all`, `delete`, `delete_all`, `explain`, `timetravel`, `export_data`, `import_data`, and hybrid-scored `search` identically over HTTP.
- **SDK ergonomics & zero-dep integrations**: Added `add_many()` batch ingestion, fluent `MemoryBuilder`, zero-third-party-dependency duck-typed helpers (`LangChainMemoryAdapter`, `LlamaIndexMemoryAdapter`, `make_fastapi_dependency`, `make_async_fastapi_dependency`, `@remember_turns`), and conservative additive stemming + concept canonicalization inside `HashEmbedder` (preserving `hash:sha256-123gram:256` model ID compatibility).
- **Runnable `v0.6.0` examples**: Added `01_quickstart_sdk.py`, `02_agent_tools_and_session.py`, `03_builder_batch_and_integrations.py`, and `04_remote_daemon_and_handoff.py` using ephemeral temp stores.

## [0.5.0] - 2026-12-21

### Added
- High-level `ChronoMemory` SDK (`client.py`), `AsyncChronoMemory` (`async_client.py`), `MemorySession` + OpenAI/Anthropic self-editing tools (`tools.py`), multi-sentence `RuleExtractor`, `MemoryOS.{delete,list_nodes,export_snapshot,import_snapshot,explain_recall}`, and `docs/09_python_sdk.md`.

## [0.4.0] - 2026-12-21

### Added
- Connected Brain Control Center (`/ui`), `chronohmgd connect`/`doctor`/`sync`/`handoff`/`service`, and auto-scoped git-repo memory across 6 coding agents.

## [0.3.1] - 2026-12-20

### Fixed
- **Gaslighting defense (`conflicts.py`, `mos.py`):** Enforced strict tier authority — `inferred` claims can no longer `TEMPORAL_SHIFT`-replace or auto-promote over `explicit`/`confirmed` standing rules, and repeated `untrusted`/`inferred` contradictions no longer erode authoritative Beta confidence (`ChronoArena` `gaslighting`: `0.0%` → **`100.0%`**!).
- **Code identifier preservation (`encoding.py`):** `normalize_proposition()` now strips only boundary markdown underscores (`_italic_`) instead of erasing underscores inside `snake_case` identifiers (`request_id`, `finance_prod`).
- **Non-finite Beta weight guard (`math_ops.py`):** `update_beta()` now rejects `NaN` and `Infinity` weights with `ValueError`.
- **Stage 2 `chronohmgd` hardening (swarm audit):** Fixed cross-DB `~/.chronohmg/archive.jsonl` pollution, deferred config validation until after file→env→CLI merge, UTF-8 byte `hmac.compare_digest` for non-ASCII Bearer tokens, HTTP/1.1 keep-alive `Connection: close` + Windows `413` drain + `Transfer-Encoding` rejection, `NaN`/`Infinity`/bool guards, MCP `tau: null` & Windows UTF-8 stdio fixes, dashboard ANSI/cp1252 hardening, and graceful `SIGTERM`/`SIGBREAK` shutdown.
- **Stage 3 `ChronoArena`:** Added `chronoarena/` (honest builtin + real LoCoMo/LongMemEval loaders, 6 automated red-team attacks, rival adapters with honest `SKIPPED` for uninstalled `mem0ai`/`graphiti-core`, scoreboard + forensics + B&W PNG report, `docs/08_chronoarena.md`).
- **Bare `pytest` usability (`pyproject.toml`):** Added `pythonpath = ["src"]` so `python -m pytest` works immediately without setting `PYTHONPATH`.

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
