"""Unified zero-dependency CLI for ChronoHMG memory operations and daemon management.

Preserves all ``v0.5.0`` local kernel commands (``demo``, ``status``, ``blame``,
``timetravel``, ``nuke``, ``compact``, ``verify-archive``), adds high-level SDK
memory verbs (``add``, ``search``, ``recall``, ``list``, ``forget``, ``history``,
``explain``, ``export``, ``import``), and delegates daemon verbs (``serve``/``up``,
``ping``, ``connect``, ``disconnect``, ``agents``, ``doctor``, ``ui``, ``top``,
``sync``, ``handoff``, ``service``, ``init-config``, ``mcp``, ``hook``) directly
to :mod:`chronohmg.daemon.cli`.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import __version__
from .client import ChronoMemory
from .daemon.mcp_server import daemon_is_alive
from .models import ChronoHMGError, SecretDetectedError
from .mos import MemoryOS

_DAEMON_COMMANDS: frozenset[str] = frozenset(
    {
        "serve",
        "up",
        "ping",
        "connect",
        "disconnect",
        "agents",
        "doctor",
        "ui",
        "top",
        "sync",
        "handoff",
        "service",
        "init-config",
        "mcp",
        "hook",
    }
)


def _find_daemon_delegation(raw_argv: list[str]) -> list[str] | None:
    """Return rewritten ``chronohmgd`` argv when ``raw_argv`` targets a daemon subcommand."""
    prefix_tokens = {"--db", "--cold-log"}
    idx = 0
    while idx < len(raw_argv):
        tok = raw_argv[idx]
        if tok == "--":
            return None
        if tok in prefix_tokens:
            idx += 2
            continue
        if tok.startswith("--db=") or tok.startswith("--cold-log="):
            idx += 1
            continue
        if tok.startswith("-"):
            return None
        if tok in _DAEMON_COMMANDS:
            forwarded = list(raw_argv[idx:])
            if forwarded[0] == "up":
                forwarded[0] = "serve"
            # Preserve an explicit top-level --db if the subcommand accepts it and didn't pass one
            if "--db" not in forwarded and not any(t.startswith("--db=") for t in forwarded):
                for j in range(idx):
                    if raw_argv[j] == "--db" and j + 1 < idx:
                        if forwarded[0] in {"serve", "mcp", "top", "connect", "doctor", "sync", "init-config", "service"}:
                            forwarded.extend(["--db", raw_argv[j + 1]])
                    elif raw_argv[j].startswith("--db="):
                        if forwarded[0] in {"serve", "mcp", "top", "connect", "doctor", "sync", "init-config", "service"}:
                            forwarded.append(raw_argv[j])
            return forwarded
        return None
    return None


def _print_json(payload: Any) -> None:
    """Write formatted UTF-8 JSON safely to stdout even on Windows cp1252 consoles."""
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        sys.stdout.write(text + "\n")
    except UnicodeEncodeError:
        sys.stdout.write(text.encode(enc, errors="replace").decode(enc, errors="replace") + "\n")
    sys.stdout.flush()


def _open_sdk_client(args: argparse.Namespace) -> ChronoMemory:
    """Open a :class:`ChronoMemory` client preferring a live daemon when appropriate."""
    url: str | None = getattr(args, "url", None)
    token: str | None = getattr(args, "token", None)
    db_explicit: bool = bool(getattr(args, "_db_explicit", False))
    effective_url = (url or "http://127.0.0.1:7437").rstrip("/")

    if url is not None or (not db_explicit and daemon_is_alive(effective_url)):
        from .daemon.auth import read_local_token

        eff_token = token if token is not None else read_local_token(args.db)
        return ChronoMemory.remote(
            effective_url,
            token=eff_token,
            agent_id=getattr(args, "agent_id", "cli") or "cli",
            default_scope=getattr(args, "scope", "global") or "global",
            budget=int(getattr(args, "budget", None) or 640),
        )

    db_path = args.db
    if not db_explicit and db_path == ":memory:":
        default_db = Path("~/.chronohmg/brain.db").expanduser()
        if default_db.is_file():
            db_path = str(default_db)
    return ChronoMemory(
        db_path=db_path,
        cold_log=args.cold_log,
        default_scope=getattr(args, "scope", "global") or "global",
        budget=int(getattr(args, "budget", None) or 640),
    )


def _handle_sdk_command(args: argparse.Namespace) -> int:
    """Execute high-level SDK memory verbs (``add``, ``search``, ``recall``, etc.)."""
    with _open_sdk_client(args) as client:
        if args.cmd == "add":
            add_res = client.add(
                args.text,
                scope=args.scope,
                source_tier=args.tier,
                turn_id=args.turn_id,
                agent_id=args.agent_id,
            )
            if args.json:
                _print_json(asdict(add_res))
            else:
                summary = ", ".join(f"{a.status}({a.confidence:.2f})" for a in add_res.actions) or "noop"
                print(f"turn={add_res.turn_id} tau={add_res.tau:.1f}: {summary}")
            return 0

        if args.cmd == "search":
            hits = client.search(
                args.query,
                scope=args.scope,
                limit=args.limit,
                budget=args.budget,
                force=args.force,
            )
            if args.json:
                _print_json({"hits": [h.to_dict() for h in hits]})
            elif not hits:
                print("(0 hits — skipped by CNE gate or no matching active memory)")
            else:
                for h in hits:
                    print(f"  [{h.scope} | C={h.confidence:.2f} | s={h.score:.2f}] {h.id}: {h.text}")
            return 0

        if args.cmd == "recall":
            recall_res = client.context(
                args.query,
                scope=args.scope,
                budget=args.budget,
                fmt=args.fmt,
                force=args.force,
            )
            if args.json:
                _print_json(asdict(recall_res))
            elif recall_res.bypassed:
                print(f"(bypassed by CNE gate — 0 tokens: {recall_res.reason})")
            else:
                print(recall_res.context)
            return 0

        if args.cmd == "list":
            nodes = client.get_all(
                scope=args.scope if args.scope != "all" else None,
                state=None if args.state == "all" else args.state,
                category=args.category,
                limit=args.limit,
            )
            if args.json:
                _print_json({"nodes": [n.to_public_dict() for n in nodes]})
            elif not nodes:
                print("(no matching memory nodes)")
            else:
                for n in nodes:
                    print(f"  [{n.scope} | {n.state.value} | C={n.confidence:.2f}] {n.id}: {n.pi}")
            return 0

        if args.cmd == "forget":
            removed = client.delete(args.mem_id, agent_id=args.agent_id, reason=args.reason)
            if args.json:
                _print_json({"ok": removed, "mem_id": args.mem_id, "deleted": removed})
            elif removed:
                print(f"Deleted {args.mem_id}")
            else:
                print(f"Memory not found: {args.mem_id}", file=sys.stderr)
            return 0 if removed else 1

        if args.cmd == "history":
            info = client.history(args.mem_id)
            if info is None:
                print(f"Memory not found: {args.mem_id}", file=sys.stderr)
                return 1
            _print_json(asdict(info))
            return 0

        if args.cmd == "explain":
            plan = client.explain(
                args.query,
                scope=args.scope,
                budget=args.budget,
                top_k=args.top_k,
            )
            _print_json(plan)
            return 0

        if args.cmd == "export":
            snap = client.export_data(
                scope=args.scope if args.scope != "all" else None,
                include_archived=args.include_archived,
            )
            if args.output:
                out_path = Path(args.output).expanduser()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                if args.json:
                    _print_json({"ok": True, "path": str(out_path), "nodes": len(snap.get("nodes", []))})
                else:
                    print(f"Exported {len(snap.get('nodes', []))} nodes to {out_path}")
            else:
                _print_json(snap)
            return 0

        if args.cmd == "import":
            in_path = Path(args.file).expanduser()
            snap = json.loads(in_path.read_text(encoding="utf-8"))
            if not isinstance(snap, dict):
                raise ValueError("import file must contain a JSON object")
            import_rep = client.import_data(snap, agent_id=args.agent_id)
            _print_json(import_rep)
            return 0

    return 0


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for the unified ``chronohmg`` command-line interface.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code (``0`` on success, ``1`` if a requested ID is missing,
        ``2`` on archive tampering, secret blocking, or ChronoHMG errors).
    """
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    delegated = _find_daemon_delegation(raw_argv)
    if delegated is not None:
        from .daemon.cli import main as daemon_main

        return daemon_main(delegated)

    db_explicit = any(tok == "--db" or tok.startswith("--db=") for tok in raw_argv)

    parser = argparse.ArgumentParser(
        prog="chronohmg",
        description="ChronoHMG Memory Operating System — Unified Memory & Daemon CLI",
        epilog=(
            "Guided workflows:\n"
            "  setup   One-command setup (token, DB, MCP configs, hooks, sync, doctor)\n"
            "  switch  Harvest newest repo transcript, print resume brief, prep target agent\n\n"
            "Daemon & connected-brain commands (forwarded to chronohmgd):\n"
            "  serve | up, ping, connect, disconnect, agents, doctor, ui, top,\n"
            "  sync, handoff, service, init-config, mcp, hook\n"
            "Example: chronohmg setup  |  chronohmg up  |  chronohmg switch codex"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"chronohmg {__version__}")
    parser.add_argument("--db", default=":memory:", help="Path to SQLite brain database")
    parser.add_argument("--cold-log", default=None, help="Path to archive.jsonl")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # Classic v0.1–v0.5 kernel commands (100% backward-compatible)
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

    # Unified v0.6.0 SDK memory verbs
    def _add_conn_args(p: argparse.ArgumentParser, *, with_scope: bool = True, with_budget: bool = False) -> None:
        p.add_argument("--url", default=None, help="Connect to chronohmgd HTTP URL")
        p.add_argument("--token", default=None, help="Optional Bearer token for daemon mode")
        p.add_argument("--agent-id", default="cli", help="Agent identity recorded in provenance")
        p.add_argument("--json", action="store_true", help="Emit structured JSON output")
        if with_scope:
            p.add_argument("--scope", default="global", help="Namespace scope (e.g. repo:api or global)")
        if with_budget:
            p.add_argument("--budget", type=int, default=None, help="Token budget override")

    p_add = sub.add_parser("add", help="Ingest text into scoped memory (daemon if running, else local DB)")
    p_add.add_argument("text")
    p_add.add_argument("--tier", default="explicit", choices=["explicit", "confirmed", "inferred", "untrusted"])
    p_add.add_argument("--turn-id", default=None)
    _add_conn_args(p_add)

    p_sr = sub.add_parser("search", help="Search scoped memory with hybrid lexical fusion")
    p_sr.add_argument("query")
    p_sr.add_argument("--limit", type=int, default=10)
    p_sr.add_argument("--force", action="store_true", help="Bypass CNE gate and force retrieval")
    _add_conn_args(p_sr, with_budget=True)

    p_rc = sub.add_parser("recall", help="Render CNE-gated, hard-budgeted prompt context")
    p_rc.add_argument("query")
    p_rc.add_argument("--fmt", default="markdown", choices=["markdown", "xml", "json", "plain"])
    p_rc.add_argument("--force", action="store_true")
    _add_conn_args(p_rc, with_budget=True)

    p_ls = sub.add_parser("list", help="List stored memory nodes")
    p_ls.add_argument("--state", default="active", choices=["active", "validated", "candidate", "stale", "archived", "all"])
    p_ls.add_argument("--category", default=None)
    p_ls.add_argument("--limit", type=int, default=100)
    _add_conn_args(p_ls)

    p_fg = sub.add_parser("forget", help="Soft-delete a memory node by ID")
    p_fg.add_argument("mem_id")
    p_fg.add_argument("--reason", default="user_deleted")
    _add_conn_args(p_fg, with_scope=False)

    p_hi = sub.add_parser("history", help="Inspect Beta evidence history and Replaces lineage")
    p_hi.add_argument("mem_id")
    _add_conn_args(p_hi, with_scope=False)

    p_ex = sub.add_parser("explain", help="Explain CNE gating and candidate ranking scores")
    p_ex.add_argument("query")
    p_ex.add_argument("--top-k", type=int, default=10)
    _add_conn_args(p_ex, with_budget=True)

    p_ep = sub.add_parser("export", help="Export a portable JSON memory snapshot")
    p_ep.add_argument("--output", "-o", default=None, help="Output JSON file path (stdout if omitted)")
    p_ep.add_argument("--include-archived", action="store_true")
    _add_conn_args(p_ep)

    p_im = sub.add_parser("import", help="Import a portable JSON snapshot with secret scanning")
    p_im.add_argument("file")
    _add_conn_args(p_im, with_scope=False)

    # Phase 4 guided workflows
    p_su = sub.add_parser("setup", help="One-command guided setup (token, DB, MCP configs, hooks, sync, doctor)")
    p_su.add_argument("--db", dest="sub_db", default=None, help="Path to SQLite brain database")
    p_su.add_argument("--repo-dir", default=None, help="Optional repo root to sync AGENTS.md and Cursor rules")
    p_su.add_argument("--targets", nargs="*", default=None, help="Optional subset of agents")
    p_su.add_argument("--url", default="http://127.0.0.1:7437", help="Local daemon HTTP URL")
    p_su.add_argument("--dry-run", action="store_true", help="Preview changes without modifying any file")
    p_su.add_argument("--no-hooks", action="store_true", help="Skip installing Claude Code hooks")
    p_su.add_argument("--no-probe", action="store_true", help="Skip isolated MCP stdio smoketest")
    p_su.add_argument("--plain", action="store_true", help="Disable ANSI colors")
    p_su.add_argument("--json", action="store_true", help="Emit structured JSON report")

    p_sw = sub.add_parser("switch", help="Harvest newest repo session, preview resume brief, and prepare target agent")
    p_sw.add_argument("agent", help="Target agent (claude-code, codex, opencode, cursor, antigravity, claude-desktop)")
    p_sw.add_argument("--db", dest="sub_db", default=None, help="Path to SQLite brain database")
    p_sw.add_argument("--repo-dir", default=None, help="Repository path (defaults to current working directory)")
    p_sw.add_argument("--scope", default=None, help="Optional explicit scope override")
    p_sw.add_argument("--budget", type=int, default=480, help="Hard token budget for the resume brief")
    p_sw.add_argument("--url", default="http://127.0.0.1:7437", help="Local daemon HTTP URL")
    p_sw.add_argument("--no-connect", action="store_true", help="Skip updating the target agent MCP config")
    p_sw.add_argument("--plain", action="store_true", help="Disable ANSI colors")
    p_sw.add_argument("--json", action="store_true", help="Emit structured JSON report")

    args = parser.parse_args(raw_argv)
    args._db_explicit = db_explicit

    try:
        if args.cmd == "setup":
            from .daemon.workflows import format_setup_report, run_setup

            db_target = args.sub_db if args.sub_db is not None else (None if (not db_explicit and args.db == ":memory:") else args.db)
            targets: list[str] | None = None
            if args.targets:
                targets = [part.strip() for item in args.targets for part in item.split(",") if part.strip()]
            setup_rep = run_setup(
                daemon_url=args.url,
                db_path=db_target,
                repo_dir=args.repo_dir,
                targets=targets,
                dry_run=args.dry_run,
                install_hooks=not args.no_hooks,
                probe_mcp=not args.no_probe,
            )
            if args.json:
                _print_json(setup_rep)
            else:
                print(format_setup_report(setup_rep, plain=args.plain))
            return 0 if setup_rep.get("ok") else 1

        if args.cmd == "switch":
            from .daemon.workflows import format_switch_report, run_switch

            db_target = args.sub_db if args.sub_db is not None else (None if (not db_explicit and args.db == ":memory:") else args.db)
            switch_rep = run_switch(
                args.agent,
                daemon_url=args.url,
                db_path=db_target,
                repo_dir=args.repo_dir,
                scope=args.scope,
                budget=args.budget,
                connect_target=not args.no_connect,
            )
            if args.json:
                _print_json(switch_rep)
            else:
                print(format_switch_report(switch_rep, plain=args.plain))
            return 0 if switch_rep.get("ok") else 1

        if args.cmd in {"add", "search", "recall", "list", "forget", "history", "explain", "export", "import"}:
            return _handle_sdk_command(args)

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
                rb_rep = mem.rollback_tainted(args.turn_id, dry_run=not args.yes)
                print(json.dumps(rb_rep.__dict__, indent=2))
                return 0

            if args.cmd == "compact":
                compact_rep = mem.compact(force=args.force)
                print(json.dumps(compact_rep.__dict__, indent=2))
                return 0

            if args.cmd == "verify-archive":
                ok, count, msg = mem.verify_archive()
                print(json.dumps({"ok": ok, "records": count, "message": msg}, indent=2))
                return 0 if ok else 2
    except SecretDetectedError as exc:
        print(f"error: secret_blocked ({', '.join(exc.rules)})", file=sys.stderr)
        return 2
    except (ChronoHMGError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
