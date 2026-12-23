# Constraint Detector Evaluation Report

- **Generated (UTC):** `2026-12-23T13:46:25Z`

> **Honesty Note:** Both built-in suites (`clean_holdout_40` and `messy_synthetic_36`) are **synthetic** test sets crafted to probe robustness (typos, Hinglish code-switching, debugging turns, and narrative traps). They are **not** real human coding-agent transcripts. Pass `--real-dir <path>` to evaluate your own anonymized Claude Code / Cursor / Codex `.jsonl` logs.

## Summary Metrics

| Suite | N | TP | FP | TN | FN | Precision | Recall | FPR | F1 |
|-------|---|----|----|----|----|-----------|--------|-----|----|
| clean_holdout_40 (synthetic) | 40 | 20 | 0 | 20 | 0 | 1.000 | 1.000 | 0.000 | 1.000 |
| messy_synthetic_36 (synthetic) | 36 | 11 | 0 | 18 | 7 | 1.000 | 0.611 | 0.000 | 0.759 |

## Failure Modes — `clean_holdout_40 (synthetic)`

- None (0 FP, 0 FN).

## Failure Modes — `messy_synthetic_36 (synthetic)`

### False Negatives (7 missed constraints)
- `[en / imperative_freeze]` freeze the checkout module for now - release cut tonight
- `[en / paraphrase_no_deps]` strictly no new runtime deps in core kernel
- `[en / paraphrase_skip]` skip modifying tests/fixtures while debugging parser
- `[hinglish / hinglish_nahi_chahiye]` is sprint me schema change bilkul nahi chahiye
- `[hinglish / hinglish_nahi_karna]` auth token expiry logic ko change nahi karna hai abhi
- `[hinglish / hinglish_casual_mat]` prod db pe directly query run mat karo yaar
- `[hinglish / hinglish_abbreviated]` koi extra package install mat krna, zero dep rakhna h

## Real Transcripts Status
- Not provided in this run (`--real-dir` omitted). Place anonymized Claude Code / Cursor / Codex `.jsonl` logs locally and run:
  `PYTHONPATH=src:. python3 benchmarks/eval_constraints.py --real-dir data/real_sessions`
