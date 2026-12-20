"""11 deterministic mathematical checks matching paper verify_math.py + exact Table 11 5-turn walkthrough."""

import math
from chronohmg import ChronoConfig, EdgeType, LifecycleState, MemoryOS, SourceTier
from chronohmg.encoding import cosine_unit, l2_normalize
from chronohmg.math_ops import (
    age_penalty,
    beta_confidence,
    chain_aware_knapsack,
    exact_knapsack_opt,
    importance_score,
    lazy_ema,
    retrieval_utility,
    sigma_state,
    submodular_marginal_gain,
    traversal_upper_bound,
    update_beta,
    update_markov_row,
)


def test_check_01_importance_worked_numbers():
    cfg = ChronoConfig()
    a = age_penalty(2.0, cfg.mu_age)
    assert math.isclose(a, 1.0 - math.exp(-0.40), rel_tol=1e-9)
    imp = importance_score(0.80, 0.90, 0.60, a, cfg)
    assert math.isclose(imp, 0.8510, abs_tol=1e-3)
    chatter = importance_score(0.10, 0.10, 0.0, 0.0, cfg)
    assert math.isclose(chatter, 0.5449, abs_tol=1e-3)
    assert imp >= cfg.theta_importance > chatter


def test_check_02_beta_monotonicity_and_diminishing_sensitivity():
    a, b = 2.0, 1.0
    for w in (1.0, 0.5, 1.0):
        old_c = beta_confidence(a, b)
        a, b, new_c = update_beta(a, b, "+", w)
        assert new_c > old_c
        assert abs(new_c - old_c) < w / ((a - w) + b)
    for w in (0.75, 0.25):
        old_c = beta_confidence(a, b)
        a, b, new_c = update_beta(a, b, "-", w)
        assert new_c < old_c
        assert abs(new_c - old_c) < w / (a + (b - w))
    assert math.isclose(a, 4.5) and math.isclose(b, 2.0)
    assert math.isclose(beta_confidence(a, b), 4.5 / 6.5, rel_tol=1e-9)
    # Contradiction divergence limit -> 0 (Axiom 5.7)
    _, _, lim_c = update_beta(5.0, 1.0, "-", 100000.0)
    assert lim_c < 1e-4
    # Reject non-positive and non-finite weights (NaN / Inf)
    import pytest
    for bad_w in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            update_beta(2.0, 1.0, "+", bad_w)


def test_check_03_sigma_state_deadlock_free_and_terminal():
    # Candidate dropped when I < theta_I
    assert sigma_state(LifecycleState.CANDIDATE, 0.60, 0.90, 0, None, 1, 0.75, 0.70) is None
    # Candidate -> Pending Buffer (validated) when I >= 0.75, C < 0.70
    assert sigma_state(LifecycleState.CANDIDATE, 0.81, 6/9, 0, None, 1, 0.75, 0.70) == LifecycleState.VALIDATED
    # Self-loop in validated while uncorroborated
    assert sigma_state(LifecycleState.VALIDATED, 0.81, 6/9, 0, None, 2, 0.75, 0.70) == LifecycleState.VALIDATED
    # Promotion to active when C = 7.5 / 10.5 = 0.7143 >= 0.70
    assert sigma_state(LifecycleState.VALIDATED, 0.81, 7.5/10.5, 0, None, 3, 0.75, 0.70) == LifecycleState.ACTIVE
    # Fast-track straight to active
    assert sigma_state(LifecycleState.CANDIDATE, 0.85, 0.90, 0, None, 3, 0.75, 0.70) == LifecycleState.ACTIVE
    # Expiry demotes active -> stale
    assert sigma_state(LifecycleState.ACTIVE, 0.85, 0.90, 1, 4.9999, 5.0, 0.75, 0.70) == LifecycleState.STALE
    # Renewal promotes stale -> active
    assert sigma_state(LifecycleState.STALE, 0.85, 0.90, 1, None, 6.0, 0.75, 0.70) == LifecycleState.ACTIVE
    # Archived is terminal
    assert sigma_state(LifecycleState.ARCHIVED, 0.99, 0.99, 0, None, 10, 0.75, 0.70) == LifecycleState.ARCHIVED


def test_check_04_lazy_ema_exactness():
    lam = 0.20
    w_step = 0.75
    traj_step = []
    for s in [0.0, 0.0, 0.0, 0.9, 0.9]:
        w_step = (1.0 - lam) * w_step + lam * s
        traj_step.append(w_step)
    assert math.isclose(traj_step[2], 0.384, rel_tol=1e-9)
    w_lazy = lazy_ema(0.75, 3.0, 0.0, lam)
    assert math.isclose(w_lazy, traj_step[2], rel_tol=1e-12)
    w_lazy = lazy_ema(w_lazy, 1.0, 0.9, lam)
    w_lazy = lazy_ema(w_lazy, 1.0, 0.9, lam)
    assert math.isclose(w_lazy, traj_step[4], rel_tol=1e-12)
    assert math.isclose(w_lazy, 0.56976, abs_tol=1e-5)


def test_check_05_multiplicative_utility_worked_numbers():
    r1 = retrieval_utility(0.92, 0.85, 0.90, 0.95)
    r2 = retrieval_utility(0.88, 0.75, 0.98, 0.80)
    r3 = retrieval_utility(0.80, 0.92, 0.70, 0.88)
    assert math.isclose(r1, 0.66861, abs_tol=1e-4)
    assert math.isclose(r2, 0.51744, abs_tol=1e-4)
    assert math.isclose(r3, 0.453376, abs_tol=1e-4)
    # Soft veto: any collapsing dimension collapses utility
    assert retrieval_utility(0.95, 0.95, 0.01, 0.95) < 0.01
    assert retrieval_utility(0.95, 0.95, 0.95, 0.01) < 0.01


def test_check_06_chain_aware_knapsack_worked_and_bound():
    utils = {"m1": 0.66861, "m2": 0.51744, "m3": 0.453376, "m4": 0.99}
    costs = {"m1": 100, "m2": 80, "m3": 70, "m4": 210}
    chosen, val = chain_aware_knapsack(utils, costs, 170, ["m1"], {})
    assert set(chosen) == {"m1", "m3"}
    assert sum(costs[i] for i in chosen) == 170
    opt = exact_knapsack_opt(utils, costs, 170)
    assert math.isclose(val, opt, rel_tol=1e-9)
    assert val >= opt / 2.0


def test_check_07_traversal_geometric_regimes():
    assert math.isclose(traversal_upper_bound(5.0, 0.5, 4), 5.0 * (1 + 0.5 + 0.25 + 0.125 + 0.0625))
    assert math.isclose(traversal_upper_bound(5.0, 1.0, 4), 25.0)  # critical linear in h+1
    assert math.isclose(traversal_upper_bound(5.0, 2.0, 4), 5.0 * 31.0)  # supercritical


def test_check_08_markov_prefetch_stochasticity_and_containment():
    row = {}
    for target in ["testing", "canary", "testing", "monitoring", "testing"]:
        row = update_markov_row(row, target, alpha_pref=0.30)
        assert math.isclose(sum(row.values()), 1.0, rel_tol=1e-9)
        assert all(p >= 0.0 for p in row.values())
    assert max(row, key=row.get) == "testing"

    with MemoryOS() as mem:
        r1 = mem.ingest("We use pytest for unit testing.", turn_id="t1", scope="repo:a")
        r2 = mem.ingest("We deploy via canary rollouts.", turn_id="t2", scope="repo:a")
        r3 = mem.ingest("Unverified guess about redis.", turn_id="t3", scope="repo:a", source_tier="untrusted")
        hubs = [n.id for n in mem.store.all_nodes(layer=1)]
        if len(hubs) >= 2:
            mem.record_concept_transition(hubs[0], hubs[1])
            spec = mem.speculative_prefetch(hubs[0])
            assert len(spec) <= mem.cfg.pref_m_spec
            # Every prefetched node must strictly belong to active K_t
            clock = mem.store.get_clock()
            for sid in spec:
                nd = mem.store.get_node(sid)
                assert nd is not None and nd.is_eligible_for_k(clock, mem.cfg.theta_confidence)
        assert r1.actions and r2.actions and r3.actions


def test_check_09_submodular_diminishing_returns():
    v_dup1 = l2_normalize([1.0, 0.0, 0.0])
    v_dup2 = l2_normalize([0.99, 0.14, 0.0])
    v_dist = l2_normalize([0.0, 0.0, 1.0])
    vecs = {"d1": v_dup1, "d2": v_dup2, "x": v_dist}
    g_empty = submodular_marginal_gain("d2", 0.8, [], lambda i: vecs[i], theta_dup=0.85, eta_red=0.65)
    g_with_dup = submodular_marginal_gain("d2", 0.8, ["d1"], lambda i: vecs[i], theta_dup=0.85, eta_red=0.65)
    g_with_dist = submodular_marginal_gain("d2", 0.8, ["x"], lambda i: vecs[i], theta_dup=0.85, eta_red=0.65)
    assert math.isclose(g_empty, 0.8)
    assert math.isclose(g_with_dist, 0.8)
    assert g_with_dup < g_empty
    assert cosine_unit(v_dup1, v_dup2) >= 0.85


def test_check_10_scoped_fork_and_zero_leak():
    with MemoryOS() as mem:
        mem.ingest("Use PostgreSQL for database.", turn_id="t1", scope="repo:prod", hint_slot="db.primary")
        res_fork = mem.ingest("Use SQLite for database.", turn_id="t2", scope="repo:sandbox", hint_slot="db.primary")
        assert res_fork.actions[0].status == "forked"
        r_prod = mem.recall("Which database do I use?", scope="repo:prod", force_retrieve=True)
        r_sand = mem.recall("Which database do I use?", scope="repo:sandbox", force_retrieve=True)
        assert "PostgreSQL" in r_prod.context and "SQLite" not in r_prod.context
        assert "SQLite" in r_sand.context and "PostgreSQL" not in r_sand.context


def test_check_11_table11_five_turn_walkthrough_and_cne():
    with MemoryOS() as mem:
        # Turn 1: generic greeting/trivia -> dropped + CNE skip
        r1 = mem.ingest("Hi, explain binary search.", turn_id="t1", scope="personal")
        assert r1.actions == []
        q1 = mem.recall("Hi, explain binary search.", scope="personal")
        assert q1.bypassed and q1.tokens_used == 0

        # Turn 2: inferred Delhi -> validated (Pending Buffer, excluded from K)
        r2 = mem.ingest("I live in Delhi for my job.", turn_id="t2", scope="personal", source_tier="inferred")
        assert r2.actions[0].status == "staged"
        delhi_id = r2.actions[0].mem_id
        assert delhi_id is not None
        assert mem.store.get_node(delhi_id).state == LifecycleState.VALIDATED
        assert delhi_id not in mem.recall("Where do I live?", scope="personal", force_retrieve=True).memory_ids

        # Turn 3: explicit standing rule -> fast-tracks to active (C=0.90)
        r3 = mem.ingest("Use Python for all backend code.", turn_id="t3", scope="personal", source_tier="explicit")
        assert r3.actions[0].status == "activated"
        assert math.isclose(r3.actions[0].confidence, 0.90, abs_tol=1e-6)

        # Turn 4: reinforce Delhi (+1.5 -> C=3.5/4.5 = 0.7778 >= 0.70) -> promoted to active!
        delhi = mem.record_feedback(delhi_id, "+", weight=1.5, turn_id="t4")
        assert delhi is not None and delhi.state == LifecycleState.ACTIVE
        assert math.isclose(delhi.confidence, 3.5 / 4.5, abs_tol=1e-4)

        # Turn 5: temporal move to Pune -> Replaces closes Delhi at tau - eps
        r5 = mem.ingest("I moved to Pune last week.", turn_id="t5", scope="personal", source_tier="explicit")
        assert r5.actions[0].status == "replaced"
        old_delhi = mem.store.get_node(delhi_id)
        assert old_delhi is not None and old_delhi.state == LifecycleState.STALE
        assert old_delhi.tau_end is not None and old_delhi.tau_end < r5.tau

        # Check live recall & adversarial lexical-bait CNE
        rec = mem.recall("Where do I live?", scope="personal", force_retrieve=True)
        assert "Pune" in rec.context and "Delhi" not in rec.context
        bait = mem.recall("For my Kafka distributed systems notes, explain consistent hashing.", scope="personal")
        assert bait.bypassed and bait.tokens_used == 0
