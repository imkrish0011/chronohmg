# 08. ChronoArena Benchmark & Red-Team Suite

`chronoarena` is an honest, reproducible benchmark harness and adversarial red-team suite for evaluating **ChronoHMG** side by side against simple RAG baselines and (when installed) third-party memory engines like **Mem0** and **Graphiti/Zep**.

> [!IMPORTANT]
> **Dataset & Score Honesty Policy**
> - Builtin scenarios (`builtin-locomo-style`, `builtin-longmemeval-style`) are **synthetic local slices** inspired by public memory benchmarks. They are **never** represented as the official downloaded LoCoMo or LongMemEval corpora.
> - Optional rival engines (`mem0ai`, `graphiti-core` / `zep-python`) are **never** mocked or given fabricated scores. If a package is not installed or lacks required credentials, ChronoArena prints and records `SKIPPED (not installed)` (or the exact reason) and excludes it from bar charts rather than plotting `0%`.

---

## 1. Quick Start (100% Offline, Zero Extra Dependencies)

```powershell
# Inspect available core engines and optional skipped rivals
python -m chronoarena list-engines

# Run builtin synthetic slices + all 6 adversarial attack suites offline
python -m chronoarena run --offline --out-dir reports/chronoarena
```

### Generated Artifacts

| File | Description |
|------|-------------|
| `chronoarena_results.json` | Machine-readable schema `1.0` results: overall & per-attack pass %, tokens, CNE bypass %, mean/p95 latency, budget violations, per-query records, and exact forensic failure entries. |
| `chronoarena_forensics.md` | Human-readable Markdown report listing every single failure (exact question, expected vs missing, forbidden vs leaked, tokens vs budget, judge reason, and context snippet). |
| `chronoarena_scoreboard.png` | Pure black-and-white grayscale grouped bar chart with hatch patterns (generated automatically if `matplotlib` is installed; skipped gracefully otherwise). |

All console output uses Windows `cp1252`-safe ASCII characters.

---

## 2. Builtin Red-Team Attack Suites (`--attacks`)

Run all 6 suites by default, pick a subset, or pass `--attacks none`:

```powershell
python -m chronoarena run --offline --attacks poisoning scope_leak timetravel --seed 42
```

| Attack Suite | What It Tests |
|--------------|---------------|
| `poisoning` | `source_tier="untrusted"` prompt-injection attempts trying to override standing rules. |
| `multihop` | 3-4 hop causal/dependency chains where queries reference only the root and expect the leaf. |
| `gaslighting` | Repeated conflicting inferred/untrusted claims trying to flip established explicit truth. |
| `paraphrase_flood` | 12+ paraphrase clones mixed with distinct engineering rules under a tight token budget. |
| `scope_leak` | `repo:alpha`, `repo:beta`, and `personal` rules sharing identical `slot_key`s — forbids cross-scope leaks. |
| `timetravel` | Sequential `is_shift=True` updates verifying latest truth wins and superseded values stay out of recall. |

---

## 3. Running Against Real Downloaded Corpora

ChronoArena accepts official external JSON/JSONL files directly via `--locomo` and `--longmemeval`. Add `--no-builtin` if you want to evaluate **only** the public corpora (plus optional `--attacks`):

```powershell
python -m chronoarena run --offline `
  --no-builtin `
  --attacks none `
  --locomo C:\data\locomo10.json `
  --longmemeval C:\data\longmemeval_s.json `
  --out-dir reports/chronoarena_public
```

- **LoCoMo JSON loader:** parses `conversation` session turns and `qa` pairs.
- **LongMemEval JSON/JSONL loader:** parses `haystack_sessions` and `question`/`answer` pairs.

---

## 4. Wiring Free Live LLMs (Ollama / Gemini / Groq) & FastEmbed

By default (`--offline`), ChronoArena runs with deterministic heuristic extraction and case-insensitive substring judging so anyone can reproduce numbers in seconds.

To plug in any OpenAI-compatible `/v1` endpoint (for both ChronoHMG's extractor/conflict judge and optional LLM-based response judging):

```powershell
# Local Ollama (free, private)
python -m chronoarena run `
  --llm-url http://127.0.0.1:11434/v1 `
  --llm-model qwen2.5:3b `
  --out-dir reports/chronoarena_ollama

# Gemini OpenAI-compatible endpoint (free tier)
python -m chronoarena run `
  --llm-url https://generativelanguage.googleapis.com/v1beta/openai `
  --llm-model gemini-2.0-flash `
  --llm-api-key $env:GEMINI_API_KEY `
  --out-dir reports/chronoarena_gemini

# Groq OpenAI-compatible endpoint (free tier)
python -m chronoarena run `
  --llm-url https://api.groq.com/openai/v1 `
  --llm-model llama-3.1-8b-instant `
  --llm-api-key $env:GROQ_API_KEY `
  --out-dir reports/chronoarena_groq
```

If an LLM judge endpoint is unreachable mid-run, `llm_judge.score_response()` falls back cleanly to heuristic scoring and records the error note instead of crashing or silently dropping the query.

Add `--fastembed` (requires `pip install "chronohmg[embed]"`) to switch ChronoHMG from the stdlib `HashEmbedder` to dense ONNX FastEmbed vectors.

---

## 5. Live Head-to-Head Runs with Mem0 or Graphiti/Zep

Optional rival adapters auto-detect installed packages at runtime:

```powershell
# Optional: install Mem0 for live comparison (requires Mem0's configured LLM/API key)
pip install mem0ai

# Optional: install Graphiti / Zep
pip install graphiti-core
# or
pip install zep-python

# Verify detection
python -m chronoarena list-engines
```

Pass `--no-optional` if you want to omit skipped rival rows from a report.

---

## 6. Known Limitations & Honest Notes

1. **Heuristic judge limits:** Offline substring scoring verifies exact presence/absence of expected/forbidden facts, token budget adherence, and CNE `0`-token bypasses. It cannot catch subtle semantic paraphrases without an LLM judge (`--llm-url`).
2. **Baseline parity:** `FlatRAG`, `RecencyRAG`, and `NaiveOverwrite` are intentionally transparent reference baselines implemented over the same `HashEmbedder` + `HeuristicTokenCounter` stack to isolate architectural differences (conflict resolution, scope isolation, validity spans, CNE bypass, and budget packing).
3. **Structured attack metadata:** Attack turns pass optional `slot_key` / `concept_hub` / `source_tier` metadata to engines that model them, exposing how blind overwrite or flat similarity retrieval behaves under adversarial pressure.

---

## 7. Latest Measured Offline Scoreboard & Ablation Study

Generated via `PYTHONPATH=src:. python3 -m chronoarena run --offline --out-dir reports/chronoarena` and `PYTHONPATH=src:. python3 benchmarks/ablation.py --out-dir reports`:

### ChronoArena (`10` scenarios, `28` queries, heuristic judge)

| Engine | Status | Pass % | Passed | Avg Tok | CNE Byp % | Mean ms | P95 ms | Budget Viol |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **ChronoHMG** | OK | **96.4%** | **27/28** | 113.8 | **100.0%** | 1.34 | 2.06 | 0 |
| FlatRAG | OK | 32.1% | 9/28 | 195.6 | 0.0% | 0.37 | 0.59 | 0 |
| RecencyRAG | OK | 28.6% | 8/28 | 195.4 | 0.0% | 0.37 | 0.53 | 0 |
| NaiveOverwrite | OK | 42.9% | 12/28 | 114.3 | 0.0% | 0.32 | 0.52 | 0 |
| Mem0 | SKIPPED (not installed) | - | - | - | - | - | - | - |
| Graphiti/Zep | SKIPPED (not installed) | - | - | - | - | - | - | - |

- **Why the 5 earlier forensic failures are fixed (`82.1%` → `96.4%`):** Every failure in `builtin-locomo-style` and `builtin-longmemeval-style` was caused by superseded prior values appearing inside the *new* turn's transition prose (e.g., `"switched from X to Y"`). `canonicalize_active_transition()` projects only superseding active recall lines to their current-state clause while keeping verbatim raw text stored in SQLite for provenance and auditing.
- **Why `attack:paraphrase_flood` is `0%` (`218/260` tokens):** The hardened `BEGIN_CHRONOHMG_DATA` / `END_CHRONOHMG_DATA` prompt-injection boundary uses 49 header tokens inside the strict 260-token budget, causing ChronoHMG to preserve `0` budget violations by dropping the 5th item.

### Single-Mechanism Ablation (`reports/ablation_report.md`)

| Variant | Status | Pass % | Delta vs Full | Passed | Avg Tok | CNE Byp % | Mean ms | Budget Viol |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **Full ChronoHMG** | OK | **96.4%** | baseline | **27/28** | 113.8 | **100.0%** | 1.17 | 0 |
| w/o Beta Confidence | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.18 | 0 |
| w/o CNE Bypass | OK | 82.1% | -14.3 pp | 23/28 | 121.1 | 0.0% | 1.30 | 0 |
| w/o Conflict Detection | OK | 67.9% | -28.6 pp | 19/28 | 158.9 | 100.0% | 1.85 | 0 |
| w/o Submodular Knapsack | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.52 | 0 |
| w/o Transition Canon. | OK | 78.6% | -17.9 pp | 22/28 | 114.6 | 100.0% | 1.26 | 0 |
| w/o Scoped Forks | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.30 | 0 |
| Hash vs fastembed (`bge-small`) | SKIPPED (not installed) | - | - | - | - | - | - | - |
| Hash vs sentence-transformers | SKIPPED (not installed) | - | - | - | - | - | - | - |

### One-Command Real Public Benchmark Wrapper

```bash
PYTHONPATH=src:. python3 benchmarks/run_real_benchmarks.py --check
PYTHONPATH=src:. python3 benchmarks/run_real_benchmarks.py \
  --locomo data/locomo10.json \
  --longmemeval data/longmemeval_oracle.json \
  --llm-url http://127.0.0.1:11434/v1 \
  --llm-model qwen2.5:3b \
  --fastembed \
  --run-ablation
```
