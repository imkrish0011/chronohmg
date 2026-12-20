"""Demonstrate provenance blame, time-travel, taint rollback, and SHA-256 cold archive verification."""

from pathlib import Path
import tempfile

from chronohmg import MemoryOS


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "audit.db"
        cold = Path(tmp) / "archive.jsonl"
        with MemoryOS(db_path=db, cold_log=cold, budget=480) as mem:
            mem.ingest("Backend framework is FastAPI.", turn_id="t1", scope="repo:api")
            mem.ingest("Backend framework switched to BadFW.", turn_id="t_poison", scope="repo:api")

            preview = mem.rollback_tainted("t_poison", dry_run=True)
            print(f"Dry-run rollback: purge={len(preview.purged)}, restore={len(preview.restored)}")

            rep = mem.rollback_tainted("t_poison", dry_run=False)
            print(f"Committed rollback: purged={len(rep.purged)}, restored={len(rep.restored)}, {rep.latency_ms:.2f} ms")

            snap = mem.snapshot_at(1.0, scope="repo:api")
            print("Snapshot at tau=1.0:", [n.pi for n in snap])

            # Supersede FastAPI cleanly, then compact the closed/stale predecessor to archive.jsonl
            mem.ingest("Backend framework switched to Litestar.", turn_id="t_migrate", scope="repo:api")
            comp = mem.compact(force=True)
            ok, count, msg = mem.verify_archive()
            print(f"Compaction evicted={comp.evicted}; archive verified ok={ok}, records={count}, msg={msg!r}")


if __name__ == "__main__":
    main()
