# ChronoHMG Ablation Study & Embedder Comparison

- **Generated (UTC):** `2026-12-23T13:45:24Z`
- **Scenarios:** `10` | **Queries:** `28`
- **Sources:** `attack:gaslighting`, `attack:multihop`, `attack:paraphrase_flood`, `attack:poisoning`, `attack:scope_leak`, `attack:timetravel`, `builtin-locomo-style`, `builtin-longmemeval-style`

> **Honesty Note:** Builtin scenarios (`builtin-locomo-style`, `builtin-longmemeval-style`) are synthetic slices, not official downloaded LoCoMo/LongMemEval corpora. Uninstalled optional embedders are marked `SKIPPED (not installed)` with zero fabricated metrics.

## Ablation Table (Single Mechanism Toggled Off)

| Variant | Status | Pass % | Delta vs Full | Passed | Avg Tok | CNE Byp % | Mean ms | P95 ms | Budget Viol |
|---------|--------|--------|---------------|--------|---------|-----------|---------|--------|-------------|
| Full ChronoHMG | OK | 96.4% | baseline | 27/28 | 113.8 | 100.0% | 1.17 | 1.74 | 0 |
| w/o Beta Confidence | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.18 | 2.41 | 0 |
| w/o CNE Bypass | OK | 82.1% | -14.3 pp | 23/28 | 121.1 | 0.0% | 1.30 | 3.00 | 0 |
| w/o Conflict Detection | OK | 67.9% | -28.6 pp | 19/28 | 158.9 | 100.0% | 1.85 | 5.02 | 0 |
| w/o Submodular Knapsack | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.52 | 3.49 | 0 |
| w/o Transition Canon. | OK | 78.6% | -17.9 pp | 22/28 | 114.6 | 100.0% | 1.26 | 2.33 | 0 |
| w/o Scoped Forks | OK | 96.4% | +0.0 pp | 27/28 | 113.8 | 100.0% | 1.30 | 2.88 | 0 |
| Hash vs fastembed (bge-small) | SKIPPED (not installed) | - | - | - | - | - | - | - | - |
| Hash vs sentence-transformers | SKIPPED (not installed) | - | - | - | - | - | - | - | - |

## Source / Attack Breakdown

| Variant | Overall | attack:gaslighting | attack:multihop | attack:paraphrase_flood | attack:poisoning | attack:scope_leak | attack:timetravel | builtin-locomo-style | builtin-longmemeval-style |
|---------|---------|---|---|---|---|---|---|---|---|
| Full ChronoHMG | 96.4% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |
| w/o Beta Confidence | 96.4% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |
| w/o CNE Bypass | 82.1% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 75.0% | 71.4% |
| w/o Conflict Detection | 67.9% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 0.0% | 62.5% | 71.4% |
| w/o Submodular Knapsack | 96.4% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |
| w/o Transition Canon. | 78.6% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 62.5% | 71.4% |
| w/o Scoped Forks | 96.4% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% |

## Skipped Optional Embedders (Zero Fabricated Numbers)

- **Hash vs fastembed (bge-small):** Optional package 'fastembed' not installed (pip install fastembed)
- **Hash vs sentence-transformers:** Optional package 'sentence-transformers' not installed (pip install sentence-transformers)

## Key Observation

Every ablation row disables exactly one equation/mechanism in `ChronoConfig` / `MemoryOS` while keeping the rest of the kernel identical.
Note on `attack:paraphrase_flood`: with the hardened `<!-- BEGIN_CHRONOHMG_DATA -->` / `<!-- END_CHRONOHMG_DATA -->` prompt-injection boundary active (~49 tokens in `HeuristicTokenCounter`), 5 full rules exceed the strict 260-token ceiling by ~6 tokens, causing ChronoHMG to preserve the hard budget guarantee (0 budget violations) by dropping the 5th item.
