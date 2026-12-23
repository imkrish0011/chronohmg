"""Tests for SQLite persistence, model-mismatch safety gate, Thm. 10.10 compaction, and hash chain tamper detection."""

from pathlib import Path

import pytest

from chronohmg import CandidateDraft, EmbedderMismatchError, LifecycleState, MemoryOS, SourceTier
from chronohmg.defaults import HashEmbedder


def test_persistence_across_reopen_and_mismatch_gate(tmp_path: Path):
    db = tmp_path / "brain.db"
    cold = tmp_path / "archive.jsonl"
    with MemoryOS(db_path=db, cold_log=cold) as mem:
        mem.ingest("Use PostgreSQL 16 for Atlas.", turn_id="t1", scope="repo:atlas")
        mem.ingest("API latency SLA must be under 80ms.", turn_id="t2", scope="repo:atlas")

    # Reopen with same embedder -> full state intact
    with MemoryOS(db_path=db, cold_log=cold) as mem2:
        rec = mem2.recall("What database and SLA for Atlas?", scope="repo:atlas", force_retrieve=True)
        assert "PostgreSQL" in rec.context and "80ms" in rec.context

    # Reopen with mismatched embedder dim -> refused!
    with pytest.raises(EmbedderMismatchError):
        MemoryOS(db_path=db, cold_log=cold, embedder=HashEmbedder(dim=64))


def test_reindex_switches_embedder_cleanly(tmp_path: Path):
    db = tmp_path / "brain.db"
    with MemoryOS(db_path=db) as mem:
        r = mem.ingest("Primary backend uses Go and Gin.", turn_id="t1", scope="repo:atlas")
        mid = r.actions[0].mem_id
        old_conf = mem.store.get_node(mid).confidence
        rebuilt = mem.reindex(HashEmbedder(dim=384))
        assert rebuilt >= 3  # L=0 + L=1 + L=2
        assert mem.store.get_node(mid).confidence == old_conf

    with MemoryOS(db_path=db, embedder=HashEmbedder(dim=384)) as mem2:
        rec = mem2.recall("backend stack Go Gin", scope="repo:atlas", force_retrieve=True)
        assert "Go" in rec.context


def test_compaction_theorem_10_10_bit_for_bit_and_hash_chain_tamper(tmp_path: Path):
    db = tmp_path / "brain.db"
    cold = tmp_path / "archive.jsonl"
    with MemoryOS(db_path=db, cold_log=cold) as mem:
        # 40 rolling migrations producing 39 stale L=0 leaves
        mem.ingest("Keep API latency under 80ms.", turn_id="inv", scope="repo:atlas", hint_slot="project.sla")
        for i in range(40):
            mem.ingest(
                f"Backend stack version v{i}.",
                turn_id=f"mig_{i}",
                scope="repo:atlas",
                candidates=[CandidateDraft(f"Backend stack version v{i}.", category="Project", slot_key="backend.ver", salience=0.92, is_shift=(i > 0))],
                tau_override=float(i + 2),
            )
        # Advance clock beyond delta_compact=450
        mem.store.set_meta("logical_clock", "600.0")

        queries = [
            "What backend stack version is active?",
            "What is my latency SLA?",
        ]
        pre = [mem.recall(q, scope="repo:atlas", force_retrieve=True, tau_now=600.0) for q in queries]
        rep = mem.compact(tau_now=600.0)
        assert rep.evicted == 39
        post = [mem.recall(q, scope="repo:atlas", force_retrieve=True, tau_now=600.0) for q in queries]

        # Bit-for-bit Theorem 10.10 invariance!
        for a, b in zip(pre, post, strict=True):
            assert a.context == b.context
            assert a.memory_ids == b.memory_ids
            assert a.tokens_used == b.tokens_used

        # Hash chain passes
        ok, count, msg = mem.verify_archive()
        assert ok and count == 39 and msg == "ok"

        # Tamper one byte in archive.jsonl -> MUST be detected!
        raw = cold.read_text(encoding="utf-8")
        cold.write_text(raw.replace("version v0", "version v999"), encoding="utf-8")
        ok2, _cnt, msg2 = mem.verify_archive()
        assert not ok2 and "mismatch" in msg2


def test_warm_stale_ttl_caps_hot_nodes(tmp_path: Path):
    db = tmp_path / "warm.db"
    with MemoryOS(db_path=db) as mem:
        mem.cfg.warm_stale_ttl = 100.0
        r = mem.ingest("Use Flask for prototype.", turn_id="t1", scope="repo:x", source_tier=SourceTier.CONFIRMED, hint_slot="backend.fw")
        mid = r.actions[0].mem_id
        assert mem.store.get_node(mid).state == LifecycleState.ACTIVE
        # Contradict active node (4 / (1+2) = 4/7 = 0.5714 in [0.45, 0.70)) -> demotes active -> stale!
        mem.record_feedback(mid, "-", weight=2.0, turn_id="t2")
        nd = mem.store.get_node(mid)
        assert nd is not None and 0.45 <= nd.confidence < 0.70 and nd.state == LifecycleState.STALE
        # Without TTL past delta_compact=450, it stays; WITH warm_stale_ttl=100, evicted at tau=600!
        rep = mem.compact(tau_now=600.0)
        assert rep.evicted == 1
        assert mem.store.get_node(mid) is None
