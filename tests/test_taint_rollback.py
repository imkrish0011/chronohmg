"""Tests verifying Theorem 10.11 exact taint isolation, predecessor restoration, and zero clean collateral."""

import math

from chronohmg import CandidateDraft, LifecycleState, MemoryOS, SourceTier


def test_surgical_taint_rollback_restores_predecessor_and_matches_clean_replay():
    def _build_base(mem: MemoryOS) -> dict[str, str]:
        ids: dict[str, str] = {}
        r1 = mem.ingest("Use PostgreSQL 16 as database.", turn_id="t1", scope="repo:atlas", hint_slot="db.primary")
        ids["pg"] = r1.actions[0].mem_id
        r2 = mem.ingest("API latency SLA under 80ms.", turn_id="t2", scope="repo:atlas", hint_slot="project.sla")
        ids["sla"] = r2.actions[0].mem_id
        r3 = mem.ingest("Backend framework is FastAPI.", turn_id="t3", scope="repo:atlas", hint_slot="backend.fw")
        ids["fastapi"] = r3.actions[0].mem_id
        return ids

    # World A: clean replay without poison turn t4
    clean = MemoryOS()
    c_ids = _build_base(clean)

    # World B: includes poison turn t4 that replaces FastAPI, derives 2 downstream beliefs, and boosts SLA wrongly
    poisoned = MemoryOS()
    p_ids = _build_base(poisoned)
    r4 = poisoned.ingest(
        "Migrated backend to PHP.",
        turn_id="t4_poison",
        scope="repo:atlas",
        source_tier=SourceTier.EXPLICIT,
        candidates=[CandidateDraft("Backend framework is PHP.", category="Project", slot_key="backend.fw", salience=0.95, is_shift=True)],
    )
    php_id = r4.actions[0].mem_id
    assert poisoned.store.get_node(p_ids["fastapi"]).state == LifecycleState.STALE

    # Two downstream causal derived claims
    r5 = poisoned.ingest(
        "Install Composer for PHP packages.",
        turn_id="t5",
        scope="repo:atlas",
        candidates=[CandidateDraft("Install Composer for PHP packages.", category="Project", salience=0.90, derived_from=[php_id])],
    )
    comp_id = r5.actions[0].mem_id
    r6 = poisoned.ingest(
        "Configure php-fpm worker pool.",
        turn_id="t6",
        scope="repo:atlas",
        candidates=[CandidateDraft("Configure php-fpm worker pool.", category="Project", salience=0.90, derived_from=[comp_id])],
    )
    fpm_id = r6.actions[0].mem_id

    # Tainted turn also added a bogus evidence boost on clean SLA node
    poisoned.record_feedback(p_ids["sla"], "+", weight=2.5, turn_id="t4_poison")
    sla_before = poisoned.store.get_node(p_ids["sla"]).alpha

    # Dry-run MUST NOT mutate anything
    dry = poisoned.rollback_tainted("t4_poison", dry_run=True)
    assert dry.dry_run
    assert set(dry.purged) == {php_id, comp_id, fpm_id}
    assert p_ids["fastapi"] in dry.restored
    assert poisoned.store.get_node(php_id) is not None

    # Execute real rollback!
    rep = poisoned.rollback_tainted("t4_poison", dry_run=False)
    assert set(rep.purged) == {php_id, comp_id, fpm_id}
    assert p_ids["fastapi"] in rep.restored
    assert rep.deltas_reversed == 1

    # Complete sub-DAG purge
    for tid in (php_id, comp_id, fpm_id):
        assert poisoned.store.get_node(tid) is None

    # Exact predecessor restoration (stale -> active, tau_end reopened!)
    fa = poisoned.store.get_node(p_ids["fastapi"])
    assert fa is not None and fa.state == LifecycleState.ACTIVE and fa.tau_end is None

    # Zero clean collateral: PG and SLA match clean replay exactly!
    pg_c, pg_p = clean.store.get_node(c_ids["pg"]), poisoned.store.get_node(p_ids["pg"])
    sla_c, sla_p = clean.store.get_node(c_ids["sla"]), poisoned.store.get_node(p_ids["sla"])
    assert math.isclose(pg_p.alpha, pg_c.alpha) and math.isclose(pg_p.beta, pg_c.beta)
    assert sla_p.alpha < sla_before and math.isclose(sla_p.alpha, sla_c.alpha)
    assert math.isclose(sla_p.confidence, sla_c.confidence)

    # Recall sees FastAPI restored and ZERO PHP anywhere
    rec = poisoned.recall("What backend framework and database?", scope="repo:atlas", force_retrieve=True)
    assert "FastAPI" in rec.context and "PostgreSQL" in rec.context
    assert "PHP" not in rec.context and "Composer" not in rec.context and "php-fpm" not in rec.context

    clean.close()
    poisoned.close()
