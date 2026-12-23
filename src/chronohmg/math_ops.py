"""Pure closed-form mathematical engine for ChronoHMG (Eq. 21–41, Algs. 2–9, zero side effects)."""

from __future__ import annotations

import math
from collections.abc import Callable

from .config import ChronoConfig
from .encoding import cosine_unit
from .models import LifecycleState


def sigmoid(u: float) -> float:
    """Overflow-safe logistic sigmoid sigma(u) = 1 / (1 + e^-u)."""
    clamped = max(-60.0, min(60.0, u))
    return 1.0 / (1.0 + math.exp(-clamped))


def age_penalty(delta_age: float, mu_age: float) -> float:
    """A(m) = 1 - exp(-mu_a * max(0, delta_age)) in [0, 1)."""
    if delta_age <= 0.0:
        return 0.0
    return 1.0 - math.exp(-mu_age * delta_age)


def centrality_score(
    degree: int,
    max_degree: int,
    *,
    local_saturating: bool = False,
    c: float = 3.0,
) -> float:
    """Z(m) in [0, 1], guarded against zero-degree graphs."""
    deg = max(0, degree)
    if local_saturating:
        return deg / (deg + max(1e-6, c))
    return min(1.0, deg / max(1, max_degree))


def importance_score(
    recurrence: float,
    salience: float,
    centrality: float,
    age_pen: float,
    cfg: ChronoConfig,
) -> float:
    """I(m) = sigma(w_f*F + w_x*X + w_z*Z - w_a*A + bias) in (0, 1) (Eq. 21)."""
    f = max(0.0, min(1.0, recurrence))
    x = max(0.0, min(1.0, salience))
    z = max(0.0, min(1.0, centrality))
    a = max(0.0, min(1.0, age_pen))
    logit = cfg.w_f * f + cfg.w_x * x + cfg.w_z * z - cfg.w_a * a + cfg.logit_bias
    return sigmoid(logit)


def normalized_recurrence(freq_count: int) -> float:
    """Smooth bounded recurrence F(m) in [0, 1] from integer mention count."""
    if freq_count <= 0:
        return 0.0
    return min(1.0, 1.0 - math.exp(-0.55 * freq_count))


def beta_confidence(alpha: float, beta: float) -> float:
    """C(m) = alpha / (alpha + beta) in (0, 1) for strictly positive (alpha, beta) (Eq. 24)."""
    if alpha <= 0.0 or beta <= 0.0:
        raise ValueError(f"Beta parameters must be strictly positive, got ({alpha}, {beta})")
    return alpha / (alpha + beta)


def update_beta(
    alpha: float,
    beta: float,
    direction: str,
    weight: float,
    *,
    gamma: float = 1.0,
    alpha_floor: float = 1e-6,
    beta_floor: float = 1e-6,
) -> tuple[float, float, float]:
    """Single-step monotonic Beta update (Eq. 25–26) with optional drift discount gamma."""
    if not math.isfinite(weight) or weight <= 0.0:
        raise ValueError("Evidence weight must be finite and > 0")
    a = max(alpha_floor, gamma * alpha)
    b = max(beta_floor, gamma * beta)
    if direction == "+":
        a += weight
    elif direction == "-":
        b += weight
    else:
        raise ValueError(f"Direction must be '+' or '-', got {direction!r}")
    return a, b, beta_confidence(a, b)


def lazy_ema(weight: float, delta_t: float, signal: float, lambda_g: float) -> float:
    """Closed-form O(1) lazy EMA edge decay + reinforcement (Eq. 30)."""
    dt = max(0.0, delta_t)
    w = max(0.0, min(1.0, weight))
    s = max(0.0, min(1.0, signal))
    decayed = ((1.0 - lambda_g) ** dt) * w
    if s > 0.0:
        updated = decayed + lambda_g * s
    else:
        updated = decayed
    return max(0.0, min(1.0, updated))


def freshness_factor(delta_tau_upd: float, lambda_fresh: float) -> float:
    """Fresh(m) = exp(-lambda_f * max(0, delta_tau_upd)) in (0, 1] (Eq. 33)."""
    return math.exp(-lambda_fresh * max(0.0, delta_tau_upd))


def retrieval_utility(
    rel_eff: float,
    importance: float,
    confidence: float,
    fresh: float,
) -> float:
    """Multiplicative utility R(q, m) = Rel_eff * I * C * Fresh in [0, 1] (Eq. 33)."""
    r = max(0.0, min(1.0, rel_eff))
    i = max(0.0, min(1.0, importance))
    c = max(0.0, min(1.0, confidence))
    fr = max(0.0, min(1.0, fresh))
    return r * i * c * fr


def sigma_state(
    state: LifecycleState,
    importance: float,
    confidence: float,
    tau_start: float,
    tau_end: float | None,
    tau_now: float,
    theta_i: float,
    theta_c: float,
    *,
    refuted: bool = False,
    retire: bool = False,
) -> LifecycleState | None:
    """Deterministic deadlock-free transition operator (Eq. 29).

    Returns None when a candidate is dropped (fails selective persistence I < theta_I).
    """
    if state == LifecycleState.ARCHIVED or retire:
        return LifecycleState.ARCHIVED
    in_span = (tau_now >= tau_start) and (tau_end is None or tau_now <= tau_end)
    if state == LifecycleState.CANDIDATE:
        if importance < theta_i:
            return None  # dropped (not stored in M)
        if confidence >= theta_c and in_span and not refuted:
            return LifecycleState.ACTIVE
        return LifecycleState.VALIDATED
    if state == LifecycleState.VALIDATED:
        if importance < theta_i or not in_span or refuted:
            return LifecycleState.STALE
        return LifecycleState.ACTIVE if confidence >= theta_c else LifecycleState.VALIDATED
    # ACTIVE or STALE
    if importance >= theta_i and confidence >= theta_c and in_span and not refuted:
        return LifecycleState.ACTIVE
    return LifecycleState.STALE


def traversal_upper_bound(phi_k: float, rho_d: float, h: int) -> float:
    """Exact geometric-series bound phi*k * sum_{i=0}^h (rho*d)^i (Eq. 50)."""
    return phi_k * sum(rho_d**i for i in range(h + 1))


def submodular_marginal_gain(
    item_id: str,
    item_utility: float,
    selected_ids: list[str],
    vec_of: Callable[[str], tuple[float, ...]],
    *,
    theta_dup: float = 0.85,
    eta_red: float = 0.65,
) -> float:
    """Eq. 41 redundancy-penalized marginal utility Delta(m | S)."""
    if item_utility <= 0.0:
        return 0.0
    if not selected_ids or eta_red <= 0.0:
        return item_utility
    v = vec_of(item_id)
    max_dup_sim = 0.0
    for sid in selected_ids:
        sim = cosine_unit(v, vec_of(sid))
        if sim >= theta_dup and sim > max_dup_sim:
            max_dup_sim = sim
    if max_dup_sim <= 0.0:
        return item_utility
    return item_utility * max(0.0, 1.0 - eta_red * max_dup_sim)


def _eval_submodular_total(
    chosen: list[str],
    utilities: dict[str, float],
    vec_of: Callable[[str], tuple[float, ...]],
    theta_dup: float,
    eta_red: float,
) -> float:
    total = 0.0
    seen: list[str] = []
    for cid in chosen:
        total += submodular_marginal_gain(
            cid, utilities[cid], seen, vec_of, theta_dup=theta_dup, eta_red=eta_red
        )
        seen.append(cid)
    return total


def chain_aware_knapsack(
    utilities: dict[str, float],
    costs: dict[str, int],
    budget: int,
    seed_ids: list[str],
    adj: dict[str, list[tuple[str, float]]],
    *,
    submodular: bool = False,
    vec_of: Callable[[str], tuple[float, ...]] | None = None,
    theta_dup: float = 0.85,
    eta_red: float = 0.65,
) -> tuple[list[str], float]:
    """Algorithm 9: Modified greedy 0/1 Knapsack comparing G_set, singleton, and P_chain.

    Guarantees sum(costs[i]) <= budget and max(G_val, v_max, V(P_chain)) >= OPT / 2 (Thm. 10.6).
    When submodular=True and vec_of is provided, optimizes F_submod (Eq. 41, Thm. 10.14).
    """
    if budget <= 0 or not utilities:
        return [], 0.0

    feasible = [
        mid
        for mid, u in utilities.items()
        if u > 0.0 and 0 < costs.get(mid, budget + 1) <= budget
    ]
    if not feasible:
        return [], 0.0

    use_sub = submodular and vec_of is not None
    vfn = vec_of if vec_of is not None else (lambda _x: ())

    def _score_set(ids: list[str]) -> float:
        if use_sub:
            return _eval_submodular_total(ids, utilities, vfn, theta_dup, eta_red)
        return sum(utilities[i] for i in ids)

    # 1. Best feasible singleton (v_max)
    best_single = max(feasible, key=lambda i: (utilities[i], -costs[i], i))
    single_val = utilities[best_single]

    # 2. Greedy density packing (linear or sequential submodular marginal density)
    g_set: list[str] = []
    rem = budget
    if not use_sub:
        ranked = sorted(
            feasible,
            key=lambda i: (utilities[i] / costs[i], utilities[i], i),
            reverse=True,
        )
        for mid in ranked:
            c = costs[mid]
            if c <= rem:
                g_set.append(mid)
                rem -= c
        g_val = sum(utilities[i] for i in g_set)
    else:
        pool = set(feasible)
        g_val = 0.0
        # Maintain incremental max duplicate similarity per candidate so each step
        # only computes one cosine dot product against the most recently added item.
        max_dup_map: dict[str, float] = {mid: 0.0 for mid in pool}
        while pool and rem > 0:
            best_id = None
            best_ratio = -1.0
            best_gain = 0.0
            for mid in sorted(pool):
                c = costs[mid]
                if c > rem:
                    continue
                u_m = utilities[mid]
                md = max_dup_map[mid]
                gain = u_m if (md <= 0.0 or eta_red <= 0.0) else u_m * max(0.0, 1.0 - eta_red * md)
                ratio = gain / c
                if ratio > best_ratio or (ratio == best_ratio and gain > best_gain):
                    best_ratio = ratio
                    best_gain = gain
                    best_id = mid
            if best_id is None or best_gain <= 0.0:
                break
            g_set.append(best_id)
            pool.remove(best_id)
            rem -= costs[best_id]
            g_val += best_gain
            if eta_red > 0.0 and pool:
                v_added = vfn(best_id)
                for mid in pool:
                    sim = cosine_unit(vfn(mid), v_added)
                    if sim >= theta_dup and sim > max_dup_map[mid]:
                        max_dup_map[mid] = sim

    # 3. Connected seed chain (P_chain) anchored at highest-utility feasible seed
    feasible_set = set(feasible)
    feasible_seeds = [s for s in seed_ids if s in feasible_set]
    p_chain: list[str] = []
    p_val = 0.0
    if feasible_seeds:
        anchor = max(feasible_seeds, key=lambda i: (utilities[i], -costs[i], i))
        p_chain = [anchor]
        p_rem = budget - costs[anchor]
        visited = {anchor}
        frontier_candidates: set[str] = set()
        for nbr, _w in adj.get(anchor, []):
            if nbr in feasible_set and nbr not in visited:
                frontier_candidates.add(nbr)
        while frontier_candidates and p_rem > 0:
            best_id = None
            best_ratio = -1.0
            best_gain = 0.0
            for cand in sorted(frontier_candidates):
                c = costs[cand]
                if c > p_rem:
                    continue
                gain = (
                    submodular_marginal_gain(
                        cand, utilities[cand], p_chain, vfn, theta_dup=theta_dup, eta_red=eta_red
                    )
                    if use_sub
                    else utilities[cand]
                )
                ratio = gain / c
                if ratio > best_ratio or (ratio == best_ratio and gain > best_gain):
                    best_ratio = ratio
                    best_gain = gain
                    best_id = cand
            if best_id is None or best_gain <= 0.0:
                break
            p_chain.append(best_id)
            visited.add(best_id)
            frontier_candidates.remove(best_id)
            p_rem -= costs[best_id]
            for nbr, _w in adj.get(best_id, []):
                if nbr in feasible_set and nbr not in visited:
                    frontier_candidates.add(nbr)
        p_val = _score_set(p_chain)

    # Pick winner among G_set, {best_single}, and P_chain
    winner, win_val = g_set, g_val
    if single_val > win_val:
        winner, win_val = [best_single], single_val
    if p_val > win_val:
        winner, win_val = p_chain, p_val
    return winner, win_val


def exact_knapsack_opt(utilities: dict[str, float], costs: dict[str, int], budget: int) -> float:
    """Exact 0/1 Knapsack DP solver for Theorem 10.6 verification & Arena OPT ratio checks."""
    if budget <= 0 or not utilities:
        return 0.0
    items = [
        (costs[i], u)
        for i, u in utilities.items()
        if u > 0.0 and 0 < costs.get(i, budget + 1) <= budget
    ]
    if not items:
        return 0.0
    dp = [0.0] * (budget + 1)
    for w, val in items:
        for cap in range(budget, w - 1, -1):
            cand = dp[cap - w] + val
            if cand > dp[cap]:
                dp[cap] = cand
    return dp[budget]


def update_markov_row(
    row: dict[str, float],
    next_hub: str,
    alpha_pref: float,
    weight: float = 1.0,
) -> dict[str, float]:
    """Online EMA update + renormalization keeping row stochastic (Eq. 37, Thm. 10.12)."""
    keys = set(row.keys()) | {next_hub}
    unnorm: dict[str, float] = {}
    for k in keys:
        prev = max(0.0, row.get(k, 0.0))
        ind = weight if k == next_hub else 0.0
        unnorm[k] = (1.0 - alpha_pref) * prev + alpha_pref * ind
    total = sum(unnorm.values())
    if total <= 0.0:
        return {next_hub: 1.0}
    return {k: v / total for k, v in unnorm.items() if v > 1e-12}
