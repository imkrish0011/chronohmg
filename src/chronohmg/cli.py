"""Minimal zero-dependency CLI for running demos, inspecting state, and auditing ChronoHMG."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .models import ChronoHMGError
from .mos import MemoryOS


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for the ``chronohmg`` command-line interface.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code (``0`` on success, ``1`` if a requested ID is missing,
        ``2`` on archive tampering or ChronoHMG errors).
    """
    parser = argparse.ArgumentParser(prog="chronohmg", description="ChronoHMG Memory Operating System CLI")
    parser.add_argument("--version", action="version", version=f"chronohmg {__version__}")
    parser.add_argument("--db", default=":memory:", help="Path to SQLite brain database")
    parser.add_argument("--cold-log", default=None, help="Path to archive.jsonl")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo", help="Run the 5-turn walkthrough + poison rollback live demo")
    sub.add_parser("status", help="Print memory tier & efficiency summary")

    p_b = sub.add_parser("blame", help="Inspect provenance and Beta history for a memory ID")
    p_b.add_argument("mem_id")

    p_t = sub.add_parser("timetravel", help="List active facts at logical clock tau")
    p_t.add_argument("--tau", type=float, required=True)
    p_t.add_argument("--scope", default="global")

    p_n = sub.add_parser("nuke", help="Preview or run surgical taint rollback")
    p_n.add_argument("turn_id")
    p_n.add_argument("--yes", action="store_true", help="Execute rollback (default is dry-run)")

    p_c = sub.add_parser("compact", help="Run tiered cold-archive compaction")
    p_c.add_argument("--force", action="store_true")

    sub.add_parser("verify-archive", help="Verify SHA-256 hash chain integrity of archive.jsonl")

    args = parser.parse_args(argv)

    try:
        with MemoryOS(db_path=args.db, cold_log=args.cold_log) as mem:
            if args.cmd == "demo":
                print("=== ChronoHMG 5-Turn Walkthrough + Poison Rollback ===")
                for tid, txt, tier in [
                    ("t1", "Hi, explain binary search.", "explicit"),
                    ("t2", "I live in Delhi for my job.", "inferred"),
                    ("t3", "Use Python for all backend code.", "explicit"),
                    ("t4", "The Delhi office commute was rough.", "inferred"),
                    ("t5", "I moved to Pune last week.", "explicit"),
                    ("t6", "Haha I actually live on Mars lol.", "explicit"),
                ]:
                    r = mem.ingest(txt, turn_id=tid, scope="personal", source_tier=tier)
                    acts = [(a.status, round(a.confidence or 0, 3)) for a in r.actions]
                    print(f"  {tid}: {txt!r} -> {acts}")
                q_gen = mem.recall("What is 2 + 2?", scope="personal")
                print(f"  CNE general bypass: bypassed={q_gen.bypassed}, tokens={q_gen.tokens_used}")
                q_mem = mem.recall("Where do I live and what backend stack do I prefer?", scope="personal")
                print(f"  Recall ({q_mem.tokens_used}/{q_mem.budget} tok):\n{q_mem.context}")
                return 0

            if args.cmd == "status":
                print(json.dumps(mem.stats(), indent=2))
                return 0

            if args.cmd == "blame":
                info = mem.blame(args.mem_id)
                if info is None:
                    print(f"Memory not found: {args.mem_id}", file=sys.stderr)
                    return 1
                print(json.dumps(info.__dict__, indent=2))
                return 0

            if args.cmd == "timetravel":
                nodes = mem.snapshot_at(args.tau, scope=args.scope)
                for n in nodes:
                    print(f"  [{n.scope} | C={n.confidence:.2f}] {n.id}: {n.pi}")
                return 0

            if args.cmd == "nuke":
                rep = mem.rollback_tainted(args.turn_id, dry_run=not args.yes)
                print(json.dumps(rep.__dict__, indent=2))
                return 0

            if args.cmd == "compact":
                rep = mem.compact(force=args.force)
                print(json.dumps(rep.__dict__, indent=2))
                return 0

            if args.cmd == "verify-archive":
                ok, count, msg = mem.verify_archive()
                print(json.dumps({"ok": ok, "records": count, "message": msg}, indent=2))
                return 0 if ok else 2
    except ChronoHMGError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
