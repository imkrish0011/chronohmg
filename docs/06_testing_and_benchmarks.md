# 06. Testing, Quality Gates & Benchmarks

`chronohmg` is verified across **four escalating layers** plus automated CI (`.github/workflows/ci.yml`). All metrics below come directly from executed runs saved in [`reports/stress_results.json`](../reports/stress_results.json).

---

## 1. Automated Pytest Suite (`49` Tests, `8` Files)

Run anytime with:

```bash
python -m pytest -v
```

| Test File | Tests | What It Verifies |
|-----------|------:|------------------|
| `tests/test_api_quality.py` | 6 | `py.typed` marker, `pyproject.toml` ↔ `__version__` sync, **100% public docstring coverage**, chunked batch SQLite reads (`950` IDs > SQLite's `999` limit), XML escaping, CLI `--version` + `__repr__`, mocked `OpenAICompatClient` HTTP `429` retry / fence stripping / dim check |
| `tests/test_verify_math.py` | 11 | Worked numbers for Eq. 21–41, Beta monotonicity, deadlock-free `σ_state`, `lazy_ema`, multiplicative utility, knapsack ≥ `OPT/2` bound, geometric traversal bound, Markov stochasticity, submodular diminishing returns, `ScopedFork` zero leak, Table 11 walkthrough + CNE bypass |
| `tests/test_encoding_redact.py` | 15 | NFC/ID determinism, `HashEmbedder` determinism, `F3`/`I8` BLOB round-trip, 11 secret-blocking patterns, JWT/URL/password masking with SHA & UUID allowlists, zero secret logging |
| `tests/test_fuzz_invariants.py` | 6 | Empty/zero-budget/tiny-budget/2,000-char boundaries + 5 random seeds (`1, 7, 42, 99, 2026` × `159` ops = `795` mixed ops) enforcing all 9 formal invariants |
| `tests/test_conflicts_scopes.py` | 4 | Untrusted replacement lock, multi-scope forks + global inheritance, corroboration merging, time-bounded temporary overrides |
| `tests/test_store_compaction.py` | 4 | Reopen persistence + `EmbedderMismatchError`, `reindex()`, Theorem 10.10 bit-equal compaction + SHA-256 tamper detection, `warm_stale_ttl` |
| `tests/test_taint_rollback.py` | 1 | Surgical taint rollback restoring predecessor (`FastAPI`) and matching full clean replay |
| `tests/test_concurrency_e2e.py` | 2 | 6-thread concurrent WAL read/write stress (zero locks) + multi-IDE handoff dogfood |
| **Total** | **49** | **49 passed (zero skips, zero warnings)** |

### The 9 Formal Invariants Checked on Every Fuzzed Seed
1. Hard token budget: `tokens_used <= B`
2. Context eligibility: recalled nodes are `ACTIVE`, `C >= theta_c`, valid at `tau`
3. Zero cross-scope leak: node scope equals query scope or `global` (or query is `global`)
4. Closed 5-state enum (`LifecycleState`)
5. Strict bounds: `0 < I(m) < 1` and `0 < C(m) < 1`
6. Strictly positive Beta priors: `alpha > 0` and `beta > 0`
7. Non-zero token cost: `token_cost >= 1`
8. Immutable core fields: `pi` and `tau_obs` never mutate after creation
9. Bounded edge weights: `0.0 <= weight <= 1.0`

---

## 2. Full 5-Suite Stress Benchmark Results (`v0.2.0`)

Reproduce everything (JSON + 4 monochrome PNG charts) with:

```bash
python benchmarks/stress_suite.py
```

### Suite 1 — Comparative Real-Library Benchmark (`60` users, `480` queries, `B = 640`)

| System | Truth Acc. | Stale Leak | Noise Res. | Scope Leak | 4-Hop Acc. | CNE Bypass | Avg Tok (All / Gen) | Savings | Mean / P95 Lat. |
|--------|-----------:|-----------:|-----------:|-----------:|-----------:|-----------:|--------------------:|--------:|----------------:|
| **ChronoHMG** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **100.0%** | **100.0%** | **80.34 / 0** | **68.06%** | **1.263 / 3.527 ms** |
| Naive Overwrite | 40.0% | 0.0% | 0.0% | 100.0% | 0.0% | 0.0% | 269.49 / 232.83 | -7.13% | 0.654 / 1.415 ms |
| Recency RAG | 80.0% | 20.0% | 0.0% | 100.0% | 0.0% | 0.0% | 253.34 / 211.88 | -0.71% | 0.714 / 1.512 ms |
| Flat RAG | 80.0% | 20.0% | 0.0% | 100.0% | 0.0% | 0.0% | 251.55 / 211.88 | 0.00% | 0.723 / 1.484 ms |

*Knapsack budget violations (`tokens_used > 640`): `0` across all 4 systems.*  
![Suite 1 Comparative Benchmark](../reports/chart_comparative.png)

### Suite 2 — 5,000-Turn SQLite WAL & Cold Compaction (`v0.2.0` Batch + C-Speed `math.sumprod`)

| Turns | Hot (Compact) | Hot (No Compact) | Hot Reduction | Cold Archived | Lat (Compact) | Lat (No Compact) | Thm 10.10 Equal |
|------:|--------------:|-----------------:|--------------:|--------------:|--------------:|-----------------:|:---------------:|
| 500 | 240 | 500 | 52.0% | 260 | **31.46 ms** | 33.46 ms | PASS |
| 1,000 | 240 | 1,000 | 76.0% | 760 | **49.63 ms** | 96.93 ms (**1.95×**) | PASS |
| 2,500 | 240 | 2,500 | 90.4% | 2,260 | **24.84 ms** | 45.81 ms (**1.84×**) | PASS |
| 5,000 | **240** | 5,000 | **95.2%** | **4,760** | **38.84 ms** | 85.00 ms (**2.19×**) | PASS |

*Archive integrity check: `archive_ok = True`, `archive_records = 4,760`, `message = "ok"`.*

#### Measured `v0.1.0` → `v0.2.0` Optimization Impact
Profiling Suite 2 exposed that `v0.1.0`'s slow latency (`133–344 ms`) came **not** primarily from SQLite, but from pure-Python generator dot products recomputed inside `submodular_marginal_gain` (`615 ms` of `657 ms` in `cProfile`!). Two zero-dependency fixes delivered massive gains:
1. Chunked batch SQLite loaders (`get_nodes_batch`, `incident_edges_batch`) eliminating N+1 reads in `recall()`.
2. C-backed `math.sumprod` (Python 3.12+) / `sum(map(operator.mul, ...))` (Python 3.10–3.11) + incremental `max_dup_sim` caching inside `chain_aware_knapsack()`.

Result at `5,000` turns: **`344.51 ms` → `38.84 ms` (`8.9×` faster than `v0.1.0`)**, and **`2.19×` faster than the uncompacted 5,000-node twin**.  
![Suite 2 Compaction](../reports/chart_compaction.png)

### Suite 3 — Upstream Extractor Noise (`0% → 30%`, `40` worlds/level)

| `p_err` | ChronoHMG Acc. | Naive Overwrite Acc. | Advantage |
|--------:|---------------:|---------------------:|----------:|
| 0% | 100.0% | 100.0% | +0.0 pts |
| 5% | 100.0% | 97.5% | +2.5 pts |
| 10% | 100.0% | 97.5% | +2.5 pts |
| 20% | **100.0%** | 67.5% | **+32.5 pts** |
| 30% | **95.0%** | 67.5% | **+27.5 pts** |

![Suite 3 Noise Resilience](../reports/chart_noise.png)

### Suite 4 — Surgical Taint Rollback (`30` worlds)

- **Purge:** `100.0%` · **Restore:** `100.0%` · **Zero Collateral:** `100.0%`
- **Speed:** Surgical mean **`1.518 ms`** vs. Clean Replay **`34.105 ms`** (**`22.47×` speedup**).

### Suite 5 — Paraphrase Flood (`12` clones + `5` distinct rules)

| Budget `B` | Linear Knapsack | Submodular `F_submod` | Gain |
|-----------:|----------------:|----------------------:|-----:|
| 160 tok | 0.0% | 40.0% | +40.0 pts |
| 220 tok | 0.0% | 40.0% | +40.0 pts |
| 300 tok | 0.0% | 40.0% | +40.0 pts |
| 420 tok | 0.0% | 40.0% | +40.0 pts |

![Suite 5 Submodular Flood](../reports/chart_submodular.png)

---

## 3. Honest Caveats & Known Ceilings

- **Mode A lexical ceiling (Suite 5):** Under zero-dependency `HashEmbedder(256)`, distinct-rule retention caps at `2/5` (`40%`) because lexical hashing cannot detect pure-synonym paraphrase clones. Use `FastEmbedAdapter` (`BAAI/bge-small-en-v1.5`) for semantic redundancy detection.
- **Mode A `RuleExtractor` coverage:** Demo Turn 4 (`"The Delhi office commute was rough."`) is dropped as unslotted casual chatter; use `OpenAICompatExtractor` (Ollama/Gemini/Groq) for subtle indirect extraction.
- **Synthetic benchmark scope:** Suites 1–5 verify engine mechanics on controlled worlds backed by real SQLite WAL. Public multi-session corpora (LoCoMo / LongMemEval) against Mem0, Zep/Graphiti, and RAG belong to the separate `ChronoArena` benchmark stage.
- **Single-sample Suite 2 checkpoints:** Checkpoint timings measure one live query each; median-of-50 multi-run profiling is planned for `ChronoArena`.

---

## 4. `v0.7.5` Evaluation Additions (Current Repo State)

The historical tables above preserve the `v0.2.0` baseline. The current repository runs **170 tests across 21 files** (`tests/test_*.py`, covering security hardening, zero-token handoff, release hardening, opt-in semantic constraints, Connected Brain `/ui`, ChronoArena, and the kernel invariants) plus three new evaluation scripts:

| Script | Output | Purpose |
|---|---|---|
| `benchmarks/ablation.py` | `reports/ablation_report.md`, `reports/ablation_results.json` | Single-mechanism ablation (Beta confidence, CNE bypass, conflict detection, submodular knapsack, transition canonicalization, scoped forks) + honest auto-detection of `fastembed` / `sentence-transformers`. |
| `benchmarks/eval_constraints.py` | `reports/constraint_eval_report.md`, `reports/constraint_eval_results.json` | Evaluates `chronohmg.constraints.is_constraint_sentence` on `clean_holdout_40` (synthetic), `messy_synthetic_36` (synthetic typos, Hinglish, debug traps), and optional `--real-dir <path>` anonymized `.jsonl` logs. |
| `benchmarks/run_real_benchmarks.py` | stdout + `--out-dir` | Checks installed optional rivals/embedders/datasets and launches `chronoarena` on real downloaded LoCoMo/LongMemEval corpora with LLM-judged mode (zero fabricated scores when absent). |

### Constraint Detector Precision / Recall / FPR (`reports/constraint_eval_report.md`)

Evaluated cold without tuning `src/chronohmg/constraints.py` to the messy fixture:

| Suite | N | TP | FP | TN | FN | Precision | Recall | FPR | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `clean_holdout_40 (synthetic)` | 40 | 20 | 0 | 20 | 0 | 1.000 | 1.000 | 0.000 | 1.000 |
| `messy_synthetic_36 (synthetic)` | 36 | 11 | 0 | 18 | 7 | 1.000 | 0.611 | 0.000 | 0.759 |

**Measured false-negative failure modes on `messy_synthetic_36`:** informal imperative `freeze the <module>`, `strictly no new ...`, `skip modifying ...`, and Hinglish variants (`mat karo`, `mat krna`, `nahi karna`, `nahi chahiye`). Zero false positives across all 38 negative cases. Both built-in suites are synthetic — pass `--real-dir <path>` to measure your own anonymized Claude Code / Cursor / Codex logs.
