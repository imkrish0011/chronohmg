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

    p_demo = sub.add_parser("demo", help="Run the 6-turn walkthrough + rollback live dashboard")
    p_demo.add_argument("--plain", action="store_true", help="Disable ANSI colors and box drawing")
    p_demo.add_argument("--json", action="store_true", help="Emit structured JSON output")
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
                from .demo_ui import run_demo

                return run_demo(mem, plain=args.plain, as_json=args.json)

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
