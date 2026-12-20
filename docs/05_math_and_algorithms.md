# 05. Formal Math & Algorithms → Code Mapping

This document bridges the *ChronoHMG* v2 research paper directly to exact functions in `src/chronohmg/` and verification tests in `tests/test_verify_math.py`.

---

## Equation-to-Code Traceability Table

| Paper Element | Formula / Definition | Python Function (`src/chronohmg/`) | Test Proof |
|---------------|----------------------|------------------------------------|------------|
| **Eq. 21** Importance Score | `I(m) = σ(w_f·F + w_x·X + w_z·Z - w_a·A + bias)` | `math_ops.importance_score()`, `normalized_recurrence()`, `age_penalty()`, `centrality_score()` | `test_check_01_importance_worked_numbers` |
| **Local Centrality** | `Z(m) = d / (d + c)` (`c = 1.0`) | `math_ops.centrality_score(..., local_saturating=True, c=1.0)` | `test_taint_rollback`, `test_check_01` |
| **Eq. 24** Beta Confidence | `C(m) = α / (α + β) ∈ (0, 1)` | `math_ops.beta_confidence()` | `test_check_02_beta_monotonicity_and_diminishing_sensitivity` |
| **Eq. 25–26** Beta Update | `α' = γα + w` (`+`) or `β' = γβ + w` (`-`) | `math_ops.update_beta()` | `test_check_02` |
| **Eq. 29** Lifecycle `σ_state` | Deadlock-free 5-state transition operator | `math_ops.sigma_state()` | `test_check_03_sigma_state_deadlock_free_and_terminal` |
| **Eq. 30** Lazy EMA Edge Decay | `w(t+Δt) = (1 - λ_g)^Δt · w + λ_g · s` | `math_ops.lazy_ema()` | `test_check_04_lazy_ema_exactness` |
| **Eq. 31–33** Multiplicative Utility | `R(q, m) = Rel_eff · I · C · exp(-λ_fresh · Δτ_upd)` | `math_ops.freshness_factor()`, `retrieval_utility()` | `test_check_05_multiplicative_utility_worked_numbers` |
| **Eq. 41** Submodular Gain | `Δ(m \| S) = U(m) · max(0, 1 - η_red · max_dup_sim)` | `math_ops.submodular_marginal_gain()` | `test_check_09_submodular_diminishing_returns` |
| **Eq. 50** Traversal Bound | `φk · Σ_{i=0}^h (ρd)^i` | `math_ops.traversal_upper_bound()` | `test_check_07_traversal_geometric_regimes` |
| **Eq. 37–38** Markov Prefetch | Stochastic EMA row update on `P_trans` | `math_ops.update_markov_row()`, `MemoryOS.speculative_prefetch()` | `test_check_08_markov_prefetch_stochasticity_and_containment` |
| **Table 10** Conflict Matrix | `{COEXIST, CORROBORATE, CONTRADICTION, TEMPORAL_SHIFT, SCOPED_FORK}` | `conflicts.classify_conflict()`, `scopes_compatible()`, `intervals_overlap()` | `test_conflicts_scopes.py` |
| **Alg. 7** 3-Tier CNE Gate | `g(q) ∈ {0, 1}` skipping general queries at `0` tok | `defaults.RuleCNEGate.needs_memory()` | `test_check_11_table11_five_turn_walkthrough_and_cne` |
| **Alg. 9 / Thm. 10.6** Knapsack | `max(G_set, {v_max}, P_chain) ≥ OPT / 2` | `math_ops.chain_aware_knapsack()`, `exact_knapsack_opt()` | `test_check_06_chain_aware_knapsack_worked_and_bound` |
| **Thm. 10.10** Cold Compaction | Bit-for-bit active retrieval equivalence after eviction | `MemoryOS.compact()`, `store.append_cold_batch()`, `verify_cold_archive()` | `test_store_compaction.py` + Stress Suite 2 |
| **Thm. 10.11** Taint Rollback | Forward BFS strictly along `DerivedFrom`, restore `prev_tau_end` | `MemoryOS.rollback_tainted()`, `store.pop_evidence_for_turns()` | `test_taint_rollback.py` + Stress Suite 4 |
| **Thm. 10.13** `ScopedFork` | Non-interference across disjoint scopes | `conflicts.scopes_compatible()`, `MemoryOS.recall()` | `test_check_10_scoped_fork_and_zero_leak` |

---

## Deadlock-Free 5-State Transition Rules (`σ_state`)

```mermaid
stateDiagram-v2
    [*] --> Candidate
    Candidate --> [*] : I < 0.75 (dropped)
    Candidate --> Validated : I >= 0.75 and C < 0.70
    Candidate --> Active : explicit (C=0.90, I >= 0.75)
    Validated --> Validated : hold / self-loop
    Validated --> Active : C >= 0.70
    Validated --> Stale : I < 0.75 or refuted or expired
    Active --> Stale : drop / contradict / close span
    Stale --> Active : re-corroborate
    Stale --> Archived : compact()
    Active --> Archived : retire / rollback
    Archived --> [*]
```

Notice two subtle invariants proven in `tests/test_verify_math.py`:
1. **`ARCHIVED` is strictly absorbing:** once archived, `sigma_state` never transitions back to any hot state.
2. **No single-turn drift from `VALIDATED` → `STALE` on weak contradiction alone:** uncorroborated guesses stay in the Pending Update Buffer until either corroborated (`ACTIVE`) or explicitly refuted/aged past thresholds.

---

## Source-Tier Initial Beta Priors

| Tier | `α₀` (default) | `β₀` (default) | Initial `C` | Replacement Authority |
|------|---------------:|---------------:|------------:|-----------------------|
| `explicit` | `9.0` | `1.0` | `0.900` | Allowed (`TEMPORAL_SHIFT`) |
| `confirmed` | `4.0` | `1.0` | `0.800` | Allowed (`TEMPORAL_SHIFT`) |
| `inferred` | `2.0` | `1.0` | `0.667` | Allowed only with shift cue & high salience |
| `untrusted` | `1.0` | `2.0` | `0.333` | **Blocked** (downgraded to `CONTRADICTION`) |

---

## Why `tau_upd` (Not `tau_obs`) Governs Age Penalty

A rule created at turn 1 and repeatedly reinforced at turns 100 and 200 is *not* stale. `MemoryOS._refresh_node_state()` therefore computes age penalty from `tau_now - node.tau_upd` (§7.12), keeping actively relied-upon standing rules healthy while letting genuinely forgotten facts decay.
