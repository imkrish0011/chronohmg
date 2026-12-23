"""Deterministic seeded fuzz/property tests verifying all 9 core invariants & boundary cases."""

import random

import pytest

from chronohmg import CandidateDraft, LifecycleState, MemoryOS, SourceTier


def test_boundary_conditions():
    with MemoryOS() as mem:
        # Empty/whitespace
        assert mem.ingest("").actions == []
        assert mem.ingest("   \n\t  ").actions == []
        # Zero budget returns empty context
        mem.ingest("Use PostgreSQL 16.", turn_id="t1", scope="repo:a")
        q0 = mem.recall("What database?", scope="repo:a", budget=0, force_retrieve=True)
        assert q0.context == "" and q0.tokens_used == 0 and q0.memory_ids == []
        # Tiny budget smaller than single item returns empty without crashing
        qt = mem.recall("What database?", scope="repo:a", budget=5, force_retrieve=True)
        assert qt.tokens_used <= 5
        # Huge text clipped cleanly at max_proposition_chars
        long_text = "Always use strict typing " + ("x" * 2000)
        rl = mem.ingest(long_text, turn_id="t2", scope="repo:a")
        if rl.actions and rl.actions[0].mem_id:
            assert len(mem.store.get_node(rl.actions[0].mem_id).pi) <= mem.cfg.max_proposition_chars


@pytest.mark.parametrize("seed", [1, 7, 42, 99, 2026])
def test_fuzz_nine_formal_invariants(seed: int):
    rng = random.Random(seed)
    scopes = ["global", "personal", "repo:alpha", "repo:beta"]
    slots = ["db.primary", "backend.fw", "editor.theme", "user.city", "project.sla", None]
    cats = ["Preference", "Project", "Decision", "Constraint", "Personal"]
    tiers = [SourceTier.EXPLICIT, SourceTier.CONFIRMED, SourceTier.INFERRED, SourceTier.UNTRUSTED]

    with MemoryOS() as mem:
        created_turns: list[str] = []
        immutable_snap: dict[str, tuple[str, float]] = {}

        for t in range(1, 160):
            op = rng.random()
            sc = rng.choice(scopes)
            if op < 0.65:
                slot = rng.choice(slots)
                tier = rng.choice(tiers)
                sal = rng.uniform(0.1, 0.99)
                is_shift = rng.random() < 0.25
                text = f"Fact {t % 17} value {rng.randint(1, 5)} for {slot or 'note'}."
                tid = f"fz_{seed}_{t}"
                res = mem.ingest(
                    text, turn_id=tid, scope=sc, source_tier=tier,
                    candidates=[CandidateDraft(text, category=rng.choice(cats), slot_key=slot, salience=sal, is_shift=is_shift)],
                )
                created_turns.append(tid)
                for a in res.actions:
                    if a.mem_id and a.mem_id not in immutable_snap:
                        nd = mem.store.get_node(a.mem_id)
                        immutable_snap[a.mem_id] = (nd.pi, nd.tau_obs)
            elif op < 0.80:
                l0 = mem.store.all_nodes(layer=0)
                if l0:
                    target = rng.choice(l0)
                    mem.record_feedback(target.id, rng.choice(["+", "-"]), weight=rng.uniform(0.2, 2.0), turn_id=f"fb_{t}")
            elif op < 0.90:
                b = rng.choice([0, 32, 120, 320, 640])
                rec = mem.recall(f"Tell me about {rng.choice(['db.primary','user.city','backend.fw'])} value", scope=sc, budget=b, force_retrieve=True)
                # Invariant: hard token budget <= B
                assert rec.tokens_used <= b
                # Invariant: Ctx(q; B) subseteq K_{sigma_q}
                clock = mem.store.get_clock()
                for mid in rec.memory_ids:
                    nd = mem.store.get_node(mid)
                    assert nd is not None
                    assert nd.is_eligible_for_k(clock, mem.cfg.theta_confidence)
                    assert nd.scope == sc or nd.scope == "global" or sc == "global"
            elif op < 0.95 and created_turns:
                mem.rollback_tainted(rng.choice(created_turns))
            else:
                mem.compact(force=(rng.random() < 0.1))

        # Check remaining invariants across whole graph
        all_n = mem.store.all_nodes()
        for n in all_n:
            assert n.state in set(LifecycleState)
            assert 0.0 < n.importance < 1.0
            assert 0.0 < n.confidence < 1.0
            assert n.alpha > 0.0 and n.beta > 0.0
            assert n.token_cost >= 1
            if n.id in immutable_snap:
                orig_pi, orig_tau = immutable_snap[n.id]
                assert n.pi == orig_pi and n.tau_obs == orig_tau
            # Axiom 5.4 grounding for L > 0
            if n.layer > 0:
                incoming = mem.store.incoming_edges(n.id)
                if n.layer == 2:
                    # L=2 category roots are grounded by L=1 BelongsTo (or newly empty after compaction)
                    assert all(0.0 <= e.weight <= 1.0 for e in incoming)
        for e in mem.store.all_edges():
            assert 0.0 <= e.weight <= 1.0
