# 02. Module-by-Module Code Guide

This guide answers **exactly which file, class, and function does what** across the core kernel (originally mapped at `17` source files / `4,160` lines in `v0.2.0`; current release is **`v0.7.5`**).

---

## Source Package (`src/chronohmg/`)

| File | Lines | Layer | What It Is For |
|------|------:|-------|----------------|
| [`__init__.py`](../src/chronohmg/__init__.py) | 95 | Public API | Re-exports all curated symbols (`MemoryOS`, `ChronoConfig`, models, enums, reports, errors, protocols), defines `__version__ = "0.7.5"`, and attaches `logging.NullHandler()` to the `chronohmg` logger. |
| [`__main__.py`](../src/chronohmg/__main__.py) | 6 | CLI Entry | Lets users invoke `python -m chronohmg <cmd>` without relying on script-path setup. |
| [`py.typed`](../src/chronohmg/py.typed) | 0 | Typing | Empty PEP 561 marker telling `mypy`, `pyright`, and IDEs that `chronohmg` ships complete inline type annotations. |
| [`config.py`](../src/chronohmg/config.py) | 157 | Pure | `ChronoConfig` dataclass holding every hyperparameter (importance weights, Beta priors, retrieval decay, knapsack penalties, compaction window, feature flags, security flags), plus `validate()`, `from_file()` (JSON/TOML), and `with_env_overrides()` (`CHRONOHMG_*`). |
| [`models.py`](../src/chronohmg/models.py) | 285 | Pure | All domain types: enums (`LifecycleState`, `SourceTier`, `EdgeType`, `ConflictOutcome`), core data objects (`MemoryNode`, `Edge`, `EvidenceRecord`, `CandidateDraft`), report dataclasses (`IngestAction`, `IngestResult`, `RecallResult`, `RollbackReport`, `CompactReport`, `BlameInfo`), `CORE_CATEGORIES`, and exceptions (`ChronoHMGError`, `SecretDetectedError`, `EmbedderMismatchError`). |
| [`protocols.py`](../src/chronohmg/protocols.py) | 54 | Contracts | Five `typing.Protocol` interfaces (`Embedder`, `Extractor`, `CNEGate`, `TokenCounter`, `ConflictJudge`) so users can plug in any ML model or custom logic via structural duck typing (no inheritance required). |
| [`tokenizer.py`](../src/chronohmg/tokenizer.py) | 40 | Pure | `HeuristicTokenCounter` (zero-dep conservative ~5% over-estimator protecting budget `B`) and optional `TiktokenCounter` (wraps `tiktoken` when installed). |
| [`encoding.py`](../src/chronohmg/encoding.py) | 152 | Pure | Deterministic text & vector encoding: 6-step NFC `normalize_proposition()`, `normalize_scope()`, `normalize_slot_key()`, `normalize_category()`, `normalize_concept_hub()`, SHA-256 ID makers (`make_memory_id`, `make_hub_id`, `make_category_id`), `l2_normalize()`, binary BLOB packing (`pack_vector` / `unpack_vector` supporting `F3` float32 and `I8` int8+scale), C-accelerated `cosine_unit()` (`math.sumprod` / `map(mul, ...)`), and `format_memory_line()`. |
| [`redact.py`](../src/chronohmg/redact.py) | 112 | Pure / Security | Pre-ingest secret & credential scanner (`scan_and_redact()`, `shannon_entropy()`, `ScanResult`). Blocks 11 API-key/PEM rules, masks JWTs / URL credentials / env secret assignments, flags mixed-case high-entropy blobs (`> 4.5` bits/char), and allowlists git SHAs & UUIDs. |
| [`defaults.py`](../src/chronohmg/defaults.py) | 188 | Mode A Defaults | Zero-dependency implementations of the core protocols: `HashEmbedder` (weighted unigrams `2.2`, bigrams `1.6`, char-3-grams `0.25` with signed SHA-256 projection), `RuleExtractor` (regex fact extractor with greeting stripping and sarcasm gate), `RuleCNEGate` (3-tier bypass skipping greetings, arithmetic, and pure general questions), and `cosine_lists()`. |
| [`math_ops.py`](../src/chronohmg/math_ops.py) | 389 | Pure Math | Side-effect-free implementations of paper Equations 21–41: `sigmoid`, `age_penalty`, `centrality_score`, `importance_score`, `normalized_recurrence`, `beta_confidence`, `update_beta`, `lazy_ema`, `freshness_factor`, `retrieval_utility`, `sigma_state`, `traversal_upper_bound`, `submodular_marginal_gain`, incremental `chain_aware_knapsack`, `exact_knapsack_opt`, and `update_markov_row`. |
| [`conflicts.py`](../src/chronohmg/conflicts.py) | 150 | Pure Logic | Exhaustive Table 10 scope-aware conflict classifier: `scopes_compatible()`, `intervals_overlap()`, `has_temporal_shift_cue()`, polarity clash heuristic, and `classify_conflict()` (enforcing that `SourceTier.UNTRUSTED` can never trigger `TEMPORAL_SHIFT`). |
| [`store.py`](../src/chronohmg/store.py) | 861 | Storage I/O | `HMGStore`: thread-safe SQLite WAL manager (6 tables, 7 indexes, `RLock`, nested `transaction()`, embedder mismatch gate), node/edge CRUD, **chunked batch loaders (`get_nodes_batch`, `incident_edges_batch`)**, `evidence_log` helpers, Markov transition persistence, bounded event ring, and SHA-256-chained JSONL cold archive (`append_cold_batch`, `append_cold_record`, `verify_cold_archive`). |
| [`mos.py`](../src/chronohmg/mos.py) | 1,338 | Kernel | `MemoryOS` facade orchestrating Algorithms 1–10: `ingest()`, `replace()`, `record_feedback()`, `link()`, `record_concept_transition()`, `speculative_prefetch()`, `recall()` (batch BFS + XML escaping + hard budget trim), `rollback_tainted()`, `compact()`, `blame()`, `snapshot_at()`, `reindex()`, `verify_archive()`, and `stats()`. Owns in-RAM `_hot_vecs` / `_hot_meta` / `_known_terms` caches and write rate limiter. |
| [`cli.py`](../src/chronohmg/cli.py) | 112 | CLI | Argparse CLI entrypoint (`chronohmg`) supporting `--version`, `--db`, `--cold-log`, and 7 subcommands (`demo`, `status`, `blame`, `timetravel`, `nuke`, `compact`, `verify-archive`) with clean `ChronoHMGError` reporting. |

---

## Optional Adapters (`src/chronohmg/adapters/`)

| File | Lines | Exported Classes | What It Is For |
|------|------:|------------------|----------------|
| [`adapters/__init__.py`](../src/chronohmg/adapters/__init__.py) | 12 | Re-exports all 5 classes | Convenient namespace (`from chronohmg.adapters import ...`). |
| [`adapters/fastembed_adapter.py`](../src/chronohmg/adapters/fastembed_adapter.py) | 35 | `FastEmbedAdapter` | Local CPU ONNX semantic embedder via `fastembed` (`pip install "chronohmg[embed]"`). Adds BGE query instruction prefix automatically and validates vector dimension. |
| [`adapters/openai_compat.py`](../src/chronohmg/adapters/openai_compat.py) | 203 | `OpenAICompatClient`, `OpenAICompatEmbedder`, `OpenAICompatExtractor`, `OpenAICompatConflictJudge` | Zero-dependency stdlib `urllib` client for Ollama, Gemini, Groq, OpenRouter, vLLM, or OpenAI. Includes retry/backoff for HTTP `429`/`5xx`, ```` ```json ```` fence stripping, structured error wrapping (`ChronoHMGError`), and embedding dimension validation. |

---

## Tests (`tests/`), Benchmarks (`benchmarks/`), Examples & Metadata

| Path | What It Contains |
|------|------------------|
| `tests/test_verify_math.py` | 11 formal theorem checks (Checks 01–11) matching paper worked numbers and Table 11 walkthrough. |
| `tests/test_encoding_redact.py` | 15 tests covering NFC normalization, deterministic IDs, `F3`/`I8` vector packing, 11 secret-blocking rules, JWT/URL/password masking, SHA/UUID allowlist, and zero-leak logging. |
| `tests/test_conflicts_scopes.py` | 4 tests for untrusted replacement blocking, `ScopedFork` isolation + global inheritance, corroboration merging, and time-bounded overrides. |
| `tests/test_store_compaction.py` | 4 tests for persistence + `EmbedderMismatchError`, `reindex()`, Theorem 10.10 bit-for-bit compaction + SHA-256 tamper detection, and `warm_stale_ttl`. |
| `tests/test_taint_rollback.py` | 1 end-to-end surgical taint rollback test proving predecessor restoration and parity with clean replay. |
| `tests/test_fuzz_invariants.py` | 6 tests: boundary edge cases (`""`, `B=0`, `B=5`, 2,000-char text) + 5 seeded fuzz runs (`1, 7, 42, 99, 2026` × 159 random ops) enforcing 9 formal invariants. |
| `tests/test_concurrency_e2e.py` | 2 tests: 6-thread concurrent read/write WAL test + multi-IDE handoff dogfood workflow. |
| `tests/test_api_quality.py` | `v0.2.0` quality contract tests: 100% public docstring enforcement, `py.typed` presence, version sync, chunked batch reads (`>900` IDs), XML escaping, CLI `--version`, and mocked adapter fence-stripping & retries. |
| `benchmarks/stress_suite.py` | Reproducible 5-suite torture harness saving JSON metrics and 4 grayscale Matplotlib PNG charts to `reports/`. |
| `examples/` | 4 runnable scripts showing quickstart, multi-scope coding agents, audit/rollback/compaction, and optional Ollama/Groq/Gemini wiring. |
| `.github/workflows/ci.yml` | GitHub Actions matrix testing Python `3.10–3.13` on Ubuntu & Windows, plus isolated wheel build/smoke check. |
| `pyproject.toml` | PEP 621 package metadata, zero runtime deps, optional extras, CLI entrypoint, `py.typed` package-data, and `ruff`/`mypy` config. |
| `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` | Standard open-source governance and release docs. |

---

## Quick Decision Table: "Where Do I Edit If I Want To...?"

| Goal | File to Edit |
|------|--------------|
| Tune thresholds, decay, or token budget | `src/chronohmg/config.py` (or pass JSON/TOML / `CHRONOHMG_*` env) |
| Add a new secret detection regex | `src/chronohmg/redact.py` (`_SECRET_BLOCK_PATTERNS` or `_MASK_PATTERNS`) |
| Add a new regex rule for offline extraction | `src/chronohmg/defaults.py` (`_RULE_PATTERNS`) |
| Plug in a new LLM or vector database | Implement protocols in `src/chronohmg/protocols.py` inside `src/chronohmg/adapters/` |
| Adjust importance / Beta / knapsack math | `src/chronohmg/math_ops.py` (keep pure & verify with `test_verify_math.py`) |
| Adjust conflict resolution or shift cues | `src/chronohmg/conflicts.py` (`_SHIFT_RE`, `classify_conflict`) |
| Add a SQLite column, index, or query helper | `src/chronohmg/store.py` |
| Add a CLI subcommand | `src/chronohmg/cli.py` |
