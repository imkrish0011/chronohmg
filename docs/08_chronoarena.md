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
