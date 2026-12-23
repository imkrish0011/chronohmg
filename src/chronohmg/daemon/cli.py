"""CLI entrypoint for ``chronohmgd`` (daemon, MCP bridge, console, hooks, sync, and diagnostics)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import ChronoConfig
from ..models import ChronoHMGError, SecretDetectedError
from ..mos import MemoryOS
from .auth import read_local_token
from .clients import build_all_ide_configs, connect_clients, disconnect_clients, get_client_statuses
from .config import DaemonConfig
from .dashboard import run_dashboard
from .doctor import format_doctor_report, run_doctor
from .hooks import (
    handle_post_commit,
    handle_pre_compact,
    handle_session_start,
    handle_stop,
    handle_stop_failure,
    handle_user_prompt_submit,
)
from .http_server import create_http_server
from .mcp_server import MCPServer, daemon_is_alive
from .scope import detect_repo_scope, sanitize_scope
from .service import install_service, service_status, uninstall_service
from .sync import sync_repo_files
from .tracker import AgentActivityTracker, derive_checkpoint_path


def build_ide_configs(daemon_url: str, *, db_path: str) -> dict[str, Any]:
    """Generate ready-to-use MCP client configurations for all 6 coding agents.

    Delegates to :func:`chronohmg.daemon.clients.build_all_ide_configs` so every
    snippet launches ``sys.executable -m chronohmg.daemon.cli mcp`` and stays
    resilient against Windows ``PATH`` issues.
    """
    return build_all_ide_configs(daemon_url, db_path=db_path, use_python_module=True)


def _safe_print(text: str, *, file: Any = None) -> None:
    """Print text safely even on Windows cp1252 terminals without raising UnicodeEncodeError."""
    stream = sys.stdout if file is None else file
    enc = getattr(stream, "encoding", None) or "utf-8"
    try:
        stream.write(text + "\n")
    except UnicodeEncodeError:
        safe = text.encode(enc, errors="replace").decode(enc, errors="replace")
        stream.write(safe + "\n")
    stream.flush()


def _reconfigure_utf8_stdio() -> None:
    """Force UTF-8 encoding on stdin/stdout when running JSON-RPC or hook pipes on Windows."""
    for stream in (sys.stdin, sys.stdout):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="strict")
            except (OSError, ValueError):
                pass


def _http_json_request(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    token: str | None = None,
    agent_id: str | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    """Perform a minimal stdlib HTTP JSON request returning ``(status_code, body_dict)``."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if agent_id:
        headers["X-ChronoHMG-Agent"] = agent_id
    data: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw.strip() else {}
            return resp.status, parsed if isinstance(parsed, dict) else {"result": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"error": raw or f"HTTP {exc.code}"}
        return exc.code, parsed if isinstance(parsed, dict) else {"error": str(parsed)}


def _parse_targets(raw_targets: list[str] | None) -> list[str] | None:
    """Flatten space-separated or comma-separated ``--targets`` arguments."""
    if not raw_targets:
        return None
    out: list[str] = []
    for item in raw_targets:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out or None


def _should_use_http(args_url: str | None, args_db: str | None, effective_url: str) -> bool:
    """Prefer HTTP daemon when reachable unless user passed an explicit ``--db`` without ``--url``."""
    if args_db is not None and args_url is None:
        return False
    return daemon_is_alive(effective_url)


def _resolve_embedded_db_path(db_path: str, *, allow_create: bool) -> str:
    """Return ``db_path`` if creatable/present, else ``:memory:`` to keep dry-run/read commands side-effect free."""
    if db_path == ":memory:" or allow_create:
        return db_path
    p = Path(db_path).expanduser()
    return str(p) if p.is_file() else ":memory:"


def _format_connect_report(report: dict[str, Any]) -> str:
    """Render a compact human-readable summary for ``chronohmgd connect``."""
    mode = "dry-run" if report.get("dry_run") else "live"
    lines = [
        f"chronohmgd connect ({mode}) — exe={report.get('command_executable')}",
        f"daemon={report.get('daemon_url')}  db={report.get('db_path')}",
        "-" * 68,
    ]
    for target, info in (report.get("clients") or {}).items():
        status = info.get("status", "?")
        path = info.get("path", "")
        bak = f" (backup: {info['backup']})" if info.get("backup") else ""
        err = f" — {info['error']}" if info.get("error") else ""
        lines.append(f"  client {target:<15s}: {status:<12s} {path}{bak}{err}")

    hooks_info = report.get("claude_code_hooks")
    if isinstance(hooks_info, dict):
        lines.append(f"  hooks  claude_code    : {hooks_info.get('status', '?'):<12s} {hooks_info.get('path', '')}")

    repo_sync = report.get("repo_sync")
    if isinstance(repo_sync, dict):
        for fname, finfo in (repo_sync.get("files") or {}).items():
            lines.append(f"  sync   {fname:<15s}: {finfo.get('status', '?'):<12s} {finfo.get('path', '')}")

    git_hook = report.get("git_hook")
    if isinstance(git_hook, dict):
        lines.append(f"  git    post-commit    : {git_hook.get('status', '?'):<12s} {git_hook.get('path') or ''}")

    probe = report.get("mcp_probe")
    if isinstance(probe, dict):
        p_ok = "ok" if probe.get("ok") else f"fail ({probe.get('error')})"
        lines.append(
            f"  probe  mcp stdio      : {p_ok} "
            f"(tools={probe.get('tools_count', 0)}, roundtrip={probe.get('roundtrip_verified', False)})"
        )

    errors = report.get("errors") or []
    if errors:
        lines.append("-" * 68)
        for err in errors:
            lines.append(f"  ERROR: {err}")
    return "\n".join(lines)


def _format_sync_report(report: dict[str, Any]) -> str:
    """Render a compact summary for ``chronohmgd sync``."""
    mode = "dry-run" if report.get("dry_run") else "synced"
    lines = [
        f"chronohmgd sync ({mode}) — scope={report.get('scope')} tokens={report.get('tokens_used', 0)}/{report.get('budget', 0)}",
    ]
    for fname, info in (report.get("files") or {}).items():
        lines.append(f"  {fname:<12s}: {info.get('status', '?'):<12s} {info.get('path', '')}")
    if report.get("blocked_rules"):
        lines.append("  blocked secret rules: " + ", ".join(report["blocked_rules"]))
    if report.get("masked_rules"):
        lines.append("  masked secret rules : " + ", ".join(report["masked_rules"]))
    return "\n".join(lines)


def _handle_handoff_save(args: argparse.Namespace, cfg: DaemonConfig) -> int:
    url = (args.url or cfg.base_url).rstrip("/")
    db = args.db or cfg.db_path
    token = args.token if args.token is not None else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
    scope = sanitize_scope(args.scope) if args.scope else detect_repo_scope(os.getcwd())
    agent_id = args.agent_id or cfg.default_agent_id

    payload: dict[str, Any] = {
        "task": args.task,
        "summary": args.summary,
        "next_steps": list(args.next or []),
        "files_touched": list(args.files or []),
        "blockers": list(args.blockers or []),
        "scope": scope,
        "agent_id": agent_id,
        "budget": args.budget,
    }
    if args.sync_dir:
        payload["sync_dir"] = args.sync_dir

    if _should_use_http(args.url, args.db, url):
        status, data = _http_json_request(
            f"{url}/v1/handoff",
            method="POST",
            payload=payload,
            token=token,
            agent_id=agent_id,
        )
        if status >= 400:
            _safe_print(f"error ({status}): {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
            return 2
        _safe_print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else f"Saved handoff checkpoint for scope '{scope}' (agent={agent_id}, mode=daemon).")
        return 0

    cp_path = derive_checkpoint_path(db)
    tracker = AgentActivityTracker(checkpoint_path=cp_path)
    with MemoryOS(
        db_path=db,
        cold_log=cfg.resolved_cold_log(db),
        config=ChronoConfig(token_budget=cfg.budget, strict_scope=cfg.strict_scope),
    ) as mem:
        clock_before = float(mem.store.get_clock())
        cp = tracker.save_checkpoint(
            scope=scope,
            agent_id=agent_id,
            task=args.task,
            summary=args.summary,
            next_steps=payload["next_steps"],
            files_touched=payload["files_touched"],
            blockers=payload["blockers"],
            logical_clock=clock_before,
            block_on_secret=True,
        )
        ingest_text = f"{cp['task']}: {cp['summary']}" if (cp["task"] and cp["summary"]) else (cp["summary"] or cp["task"])
        ing_res = mem.ingest(ingest_text, scope=scope, agent_id=agent_id, source_tier="explicit")
        cp = tracker.save_checkpoint(
            scope=scope,
            agent_id=agent_id,
            task=cp["task"],
            summary=cp["summary"],
            next_steps=cp["next_steps"],
            files_touched=cp["files_touched"],
            blockers=cp["blockers"],
            logical_clock=ing_res.tau,
            block_on_secret=True,
        )
        out: dict[str, Any] = {"ok": True, "checkpoint": cp, "ingest": asdict(ing_res)}
        if args.sync_dir:
            out["sync"] = sync_repo_files(
                mem,
                tracker=tracker,
                repo_dir=args.sync_dir,
                scope=scope,
                budget=args.budget,
            )
    _safe_print(json.dumps(out, indent=2, ensure_ascii=False) if args.json else f"Saved handoff checkpoint for scope '{scope}' (agent={agent_id}, mode=embedded).")
    return 0


def _handle_handoff_resume(args: argparse.Namespace, cfg: DaemonConfig) -> int:
    url = (args.url or cfg.base_url).rstrip("/")
    db = args.db or cfg.db_path
    token = (
        args.token
        if args.token is not None
        else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
    )
    eff_cwd = getattr(args, "cwd", None) or os.getcwd()
    scope = sanitize_scope(args.scope) if args.scope else detect_repo_scope(eff_cwd)

    if _should_use_http(args.url, args.db, url):
        qs = urllib.parse.urlencode(
            {"scope": scope, "budget": args.budget, "next_agent": args.next_agent, "cwd": eff_cwd}
        )
        status, data = _http_json_request(
            f"{url}/v1/handoff?{qs}",
            method="GET",
            token=token,
            agent_id=args.next_agent,
        )
        if status >= 400:
            _safe_print(f"error ({status}): {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
            return 2
        if args.json:
            _safe_print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            _safe_print(str(data.get("prompt", "")))
        return 0

    open_db = _resolve_embedded_db_path(db, allow_create=False)
    cp_path = derive_checkpoint_path(db) if db != ":memory:" else None
    tracker = AgentActivityTracker(checkpoint_path=cp_path)
    with MemoryOS(
        db_path=open_db,
        cold_log=cfg.resolved_cold_log(open_db) if open_db != ":memory:" else None,
        config=ChronoConfig(token_budget=cfg.budget, strict_scope=cfg.strict_scope),
    ) as mem:
        if eff_cwd:
            try:
                from .harvester import harvest_latest_for_repo

                harvest_latest_for_repo(eff_cwd, db_path=open_db, store=mem.store, scope=scope)
            except Exception:
                pass
        packet = tracker.build_handoff_packet(mem, scope, budget=args.budget, next_agent=args.next_agent)
    if args.json:
        _safe_print(json.dumps(packet, indent=2, ensure_ascii=False))
    else:
        _safe_print(str(packet.get("prompt", "")))
    return 0


def _handle_hook(args: argparse.Namespace, cfg: DaemonConfig) -> int:
    """Execute IDE/git hook handlers while always exiting ``0`` so coding tools never block."""
    _reconfigure_utf8_stdio()
    try:
        url = (args.url or cfg.base_url).rstrip("/")
        db = args.db or cfg.db_path
        token = args.token if args.token is not None else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
        agent_id = args.agent_id or "claude-code"

        if args.hook_cmd == "session-start":
            brief = handle_session_start(
                daemon_url=url,
                db_path=db,
                cwd=args.cwd,
                scope=args.scope,
                agent_id=agent_id,
                budget=args.budget,
                token=token,
            )
            if brief:
                _safe_print(brief)
            return 0

        if args.hook_cmd == "stop":
            payload_text = ""
            if sys.stdin is not None and not sys.stdin.isatty():
                try:
                    payload_text = sys.stdin.read()
                except (OSError, UnicodeDecodeError):
                    payload_text = ""
            stop_res = handle_stop(
                daemon_url=url,
                db_path=db,
                payload_text=payload_text,
                cwd=args.cwd,
                scope=args.scope,
                agent_id=agent_id,
                token=token,
            )
            _safe_print(json.dumps(stop_res, ensure_ascii=False))
            return 0

        if args.hook_cmd in ("user-prompt-submit", "pre-compact", "stop-failure"):
            payload_text = ""
            if sys.stdin is not None and not sys.stdin.isatty():
                try:
                    payload_text = sys.stdin.read()
                except (OSError, UnicodeDecodeError):
                    payload_text = ""
            fn = {
                "user-prompt-submit": handle_user_prompt_submit,
                "pre-compact": handle_pre_compact,
                "stop-failure": handle_stop_failure,
            }[args.hook_cmd]
            hook_res = fn(db_path=db, payload_text=payload_text, cwd=args.cwd, scope=args.scope, agent_id=agent_id)
            _safe_print(json.dumps(hook_res, ensure_ascii=False))
            return 0

        if args.hook_cmd == "post-commit":
            pc_res = handle_post_commit(
                daemon_url=url,
                db_path=db,
                repo_dir=args.cwd,
                token=token,
            )
            _safe_print(json.dumps(pc_res, ensure_ascii=False))
            return 0
    except Exception:
        return 0
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for the ``chronohmgd`` local Memory Kernel Daemon CLI."""
    parser = argparse.ArgumentParser(
        prog="chronohmgd",
        description="ChronoHMG Memory Kernel Daemon (HTTP + Brain Console + MCP + Auto-Connect)",
    )
    parser.add_argument("--version", action="version", version=f"chronohmgd {__version__}")
    parser.add_argument("--config", default=None, help="Optional JSON config path")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_s = sub.add_parser("serve", help="Run the localhost HTTP JSON memory daemon and /ui console")
    p_s.add_argument("--host", default=None)
    p_s.add_argument("--port", type=int, default=None)
    p_s.add_argument("--db", default=None)
    p_s.add_argument("--cold-log", default=None)
    p_s.add_argument("--budget", type=int, default=None)
    p_s.add_argument("--token", default=None, help="Optional Bearer token (or CHRONOHMGD_AUTH_TOKEN)")
    p_s.add_argument("--compact-interval", type=float, default=None, help="Background compaction seconds (0=off)")

    p_m = sub.add_parser("mcp", help="Run MCP JSON-RPC 2.0 stdio server (proxies live daemon if running)")
    p_m.add_argument("--url", default=None, help="Daemon HTTP URL (auto-proxies if alive)")
    p_m.add_argument("--db", default=None, help="Fallback SQLite DB path for standalone embedded mode")
    p_m.add_argument("--scope", default=None, help="Default namespace scope (auto-detected from git when global)")
    p_m.add_argument("--agent-id", default=None, help="Agent identifier shown in Brain Console (e.g. codex, claude-code)")
    p_m.add_argument("--token", default=None, help="Optional Bearer token for daemon proxy mode")
    p_m.add_argument("--standalone", action="store_true", help="Force direct SQLite mode (skip HTTP probe)")

    p_t = sub.add_parser("top", help="Launch live htop-style terminal dashboard")
    p_t.add_argument("--url", default=None, help="Daemon HTTP URL (default: http://127.0.0.1:7437)")
    p_t.add_argument("--db", default=None, help="Read SQLite DB directly when daemon is offline")
    p_t.add_argument("--token", default=None)
    p_t.add_argument("--interval", type=float, default=1.0)
    p_t.add_argument("--once", action="store_true", help="Print a single dashboard frame and exit")

    p_p = sub.add_parser("ping", help="Check if chronohmgd serve is alive")
    p_p.add_argument("--url", default=None)

    p_i = sub.add_parser("init-config", help="Print ready-to-paste MCP configs for all 6 coding agents")
    p_i.add_argument("--url", default=None)
    p_i.add_argument("--db", default=None)

    p_c = sub.add_parser("connect", help="Auto-configure coding agents, hooks, and repo mirror files safely")
    p_c.add_argument("--targets", nargs="*", default=None, help="Subset of agents (space or comma separated)")
    p_c.add_argument("--repo-dir", default=None, help="Optional repo directory to sync AGENTS.md/CLAUDE.md/.cursor")
    p_c.add_argument("--dry-run", action="store_true", help="Preview changes without modifying any file")
    p_c.add_argument("--no-hooks", action="store_true", help="Skip installing Claude Code hooks")
    p_c.add_argument("--git-hook", action="store_true", help="Install non-blocking .git/hooks/post-commit hook")
    p_c.add_argument("--no-probe", action="store_true", help="Skip isolated MCP stdio smoketest")
    p_c.add_argument("--url", default=None)
    p_c.add_argument("--db", default=None)
    p_c.add_argument("--json", action="store_true", help="Emit raw JSON report")

    p_dc = sub.add_parser("disconnect", help="Safely remove ONLY ChronoHMG MCP entries (and Claude hooks)")
    p_dc.add_argument("--targets", nargs="*", default=None, help="Subset of agents (space or comma separated)")
    p_dc.add_argument("--dry-run", action="store_true", help="Preview removals without modifying any file")
    p_dc.add_argument("--json", action="store_true", help="Emit raw JSON report")

    p_ag = sub.add_parser("agents", help="Show connection status across all 6 supported coding agents")
    p_ag.add_argument("--json", action="store_true", help="Emit raw JSON status list")

    p_d = sub.add_parser("doctor", help="Run read-only diagnostics on Python, daemon, WAL, archives, and IDEs")
    p_d.add_argument("--url", default=None)
    p_d.add_argument("--db", default=None)
    p_d.add_argument("--repo-dir", default=None)
    p_d.add_argument("--token", default=None)
    p_d.add_argument("--probe-mcp", action="store_true", help="Run real isolated MCP stdio smoketest")
    p_d.add_argument("--plain", action="store_true", help="Disable ANSI color output")
    p_d.add_argument("--json", action="store_true", help="Emit structured JSON diagnostics")

    p_sy = sub.add_parser("sync", help="Mirror active ChronoHMG rules and handoff checkpoint into repo files")
    p_sy.add_argument("--repo-dir", default=None)
    p_sy.add_argument("--scope", default=None)
    p_sy.add_argument("--budget", type=int, default=480)
    p_sy.add_argument("--dry-run", action="store_true")
    p_sy.add_argument("--url", default=None)
    p_sy.add_argument("--db", default=None)
    p_sy.add_argument("--token", default=None)
    p_sy.add_argument("--json", action="store_true")

    p_hf = sub.add_parser("handoff", help="Save or resume cross-agent handoff checkpoints")
    hf_sub = p_hf.add_subparsers(dest="handoff_cmd", required=True)
    p_hfs = hf_sub.add_parser("save", help="Save a secret-scanned handoff checkpoint for the current scope")
    p_hfs.add_argument("--task", required=True)
    p_hfs.add_argument("--summary", required=True)
    p_hfs.add_argument("--next", dest="next", nargs="+", action="extend", default=[], help="Next step(s)")
    p_hfs.add_argument("--files", nargs="+", action="extend", default=[], help="File(s) touched")
    p_hfs.add_argument("--blockers", nargs="+", action="extend", default=[], help="Blocker(s)")
    p_hfs.add_argument("--agent-id", default=None)
    p_hfs.add_argument("--scope", default=None)
    p_hfs.add_argument("--budget", type=int, default=480)
    p_hfs.add_argument("--sync-dir", default=None, help="Optional repo dir to refresh AGENTS.md after save")
    p_hfs.add_argument("--url", default=None)
    p_hfs.add_argument("--db", default=None)
    p_hfs.add_argument("--token", default=None)
    p_hfs.add_argument("--json", action="store_true")

    p_hfr = hf_sub.add_parser("resume", help="Print the compact handoff prompt for the next coding agent")
    p_hfr.add_argument("--scope", default=None)
    p_hfr.add_argument("--cwd", default=None)
    p_hfr.add_argument("--budget", type=int, default=480)
    p_hfr.add_argument("--next-agent", default="next")
    p_hfr.add_argument("--url", default=None)
    p_hfr.add_argument("--db", default=None)
    p_hfr.add_argument("--token", default=None)
    p_hfr.add_argument("--json", action="store_true")

    p_hk = sub.add_parser("hook", help="Deterministic IDE/git hook handler (always exits 0)")
    p_hk.add_argument("hook_cmd", choices=["session-start", "user-prompt-submit", "pre-compact", "stop", "stop-failure", "post-commit"])
    p_hk.add_argument("--cwd", default=None)
    p_hk.add_argument("--scope", default=None)
    p_hk.add_argument("--agent-id", default=None)
    p_hk.add_argument("--budget", type=int, default=420)
    p_hk.add_argument("--url", default=None)
    p_hk.add_argument("--db", default=None)
    p_hk.add_argument("--token", default=None)

    p_sv = sub.add_parser("service", help="Manage user-level OS auto-start launcher for chronohmgd")
    p_sv.add_argument("service_cmd", choices=["install", "status", "uninstall"])
    p_sv.add_argument("--dry-run", action="store_true")
    p_sv.add_argument("--url", default=None)
    p_sv.add_argument("--db", default=None)
    p_sv.add_argument("--host", default=None)
    p_sv.add_argument("--port", type=int, default=7437)

    p_ui = sub.add_parser("ui", help="Print the local Brain Console URL (and optionally open a browser)")
    p_ui.add_argument("--url", default=None)
    p_ui.add_argument("--open", action="store_true", help="Open the Brain Console in the default browser")

    args = parser.parse_args(argv)
    try:
        base_cfg = DaemonConfig.from_file(args.config, validate=False) if args.config else DaemonConfig()
        cfg = base_cfg.with_env_overrides(validate=False)

        if args.cmd == "serve":
            if args.host is not None:
                cfg.host = args.host
            if args.port is not None:
                cfg.port = args.port
            if args.db is not None:
                cfg.db_path = args.db
            if args.cold_log is not None:
                cfg.cold_log = args.cold_log
            if args.budget is not None:
                cfg.budget = args.budget
            if args.token is not None:
                cfg.auth_token = args.token.strip() or None
            if args.compact_interval is not None:
                cfg.compact_interval_sec = args.compact_interval
            cfg.validate()

            server, runtime = create_http_server(cfg)
            runtime.start_background_tasks()

            def _handle_stop(_signum: int, _frame: object) -> None:
                threading.Thread(target=server.shutdown, daemon=True).start()

            prev_handlers: list[tuple[int, object]] = []
            for sig_name in ("SIGTERM", "SIGBREAK"):
                sig = getattr(signal, sig_name, None)
                if sig is None:
                    continue
                try:
                    prev_handlers.append((sig, signal.signal(sig, _handle_stop)))
                except (OSError, ValueError):
                    pass

            print(
                f"chronohmgd v{__version__} listening on {cfg.base_url} "
                f"(ui={cfg.base_url}/ui, db={runtime.mem.store.db_path}, auth={'on' if cfg.auth_token else 'off'})",
                flush=True,
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nShutting down chronohmgd...", flush=True)
            finally:
                for sig, prev in prev_handlers:
                    try:
                        signal.signal(sig, prev)  # type: ignore[arg-type]
                    except (OSError, ValueError):
                        pass
                server.server_close()
                runtime.close()
            return 0

        if args.cmd == "mcp":
            _reconfigure_utf8_stdio()
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            scope = args.scope or cfg.default_scope
            token = (
                args.token
                if args.token is not None
                else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
            )
            agent_id = args.agent_id
            repo_cwd = getattr(args, "cwd", None) or os.getcwd()

            if not args.standalone and daemon_is_alive(url):
                print(f"[chronohmgd-mcp] proxying live daemon at {url}", file=sys.stderr, flush=True)
                srv = MCPServer(
                    daemon_url=url,
                    auth_token=token,
                    default_scope=scope,
                    agent_id=agent_id,
                    repo_cwd=repo_cwd,
                    auto_scope=cfg.auto_scope,
                )
                srv.serve_stdio()
                return 0

            print(f"[chronohmgd-mcp] embedded WAL mode on {db}", file=sys.stderr, flush=True)
            with MemoryOS(
                db_path=db,
                cold_log=cfg.resolved_cold_log(db),
                config=ChronoConfig(token_budget=cfg.budget, strict_scope=cfg.strict_scope),
            ) as mem:
                srv = MCPServer(
                    mem=mem,
                    default_scope=scope,
                    agent_id=agent_id,
                    repo_cwd=repo_cwd,
                    auto_scope=cfg.auto_scope,
                )
                srv.serve_stdio()
            return 0

        if args.cmd == "top":
            url = args.url or cfg.base_url
            token = args.token if args.token is not None else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
            if args.db:
                return run_dashboard(db_path=args.db, interval=args.interval, once=args.once)
            return run_dashboard(daemon_url=url, auth_token=token, interval=args.interval, once=args.once)

        if args.cmd == "ping":
            url = (args.url or cfg.base_url).rstrip("/")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=2.0) as resp:
                    print(resp.read().decode("utf-8"))
                    return 0
            except (urllib.error.URLError, OSError) as exc:
                print(f"unreachable: {exc}", file=sys.stderr)
                return 1

        if args.cmd == "init-config":
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            print(json.dumps(build_ide_configs(url, db_path=db), indent=2))
            return 0

        if args.cmd == "connect":
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            report = connect_clients(
                daemon_url=url,
                db_path=db,
                targets=_parse_targets(args.targets),
                repo_dir=args.repo_dir,
                dry_run=args.dry_run,
                install_hooks=not args.no_hooks,
                install_git_hook=args.git_hook,
                probe_mcp=not args.no_probe,
            )
            if args.json:
                _safe_print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                _safe_print(_format_connect_report(report))
            return 0 if report.get("ok") else 1

        if args.cmd == "disconnect":
            report = disconnect_clients(targets=_parse_targets(args.targets), dry_run=args.dry_run)
            if args.json:
                _safe_print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                mode = "dry-run" if report.get("dry_run") else "live"
                _safe_print(f"chronohmgd disconnect ({mode})")
                for target, info in (report.get("clients") or {}).items():
                    _safe_print(f"  client {target:<15s}: {info.get('status', '?'):<16s} {info.get('path', '')}")
                hk = report.get("claude_code_hooks")
                if isinstance(hk, dict):
                    _safe_print(f"  hooks  claude_code    : {hk.get('status', '?'):<16s} {hk.get('path', '')}")
            return 0 if report.get("ok") else 1

        if args.cmd == "agents":
            statuses = get_client_statuses()
            if args.json:
                _safe_print(json.dumps({"clients": statuses}, indent=2, ensure_ascii=False))
            else:
                for st in statuses:
                    flag = "CORRUPT" if st["corrupt"] else ("CONNECTED" if st["connected"] else "not connected")
                    _safe_print(f"  {st['label']:<16s} ({st['target']:<14s}): {flag:<14s} {st['path']}")
            return 0

        if args.cmd == "doctor":
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            token = args.token if args.token is not None else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
            report = run_doctor(
                daemon_url=url,
                db_path=db,
                repo_dir=args.repo_dir,
                token=token,
                probe_mcp=args.probe_mcp,
            )
            if args.json:
                _safe_print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                _safe_print(format_doctor_report(report, use_color=(not args.plain and sys.stdout.isatty())))
            return 0 if report.get("ok") else 1

        if args.cmd == "sync":
            url = (args.url or cfg.base_url).rstrip("/")
            db = args.db or cfg.db_path
            token = args.token if args.token is not None else (cfg.auth_token or read_local_token(getattr(args, "db", None) or cfg.db_path))
            repo_dir = args.repo_dir or os.getcwd()
            if _should_use_http(args.url, args.db, url):
                payload: dict[str, Any] = {
                    "repo_dir": repo_dir,
                    "budget": args.budget,
                    "dry_run": args.dry_run,
                }
                if args.scope:
                    payload["scope"] = args.scope
                status, data = _http_json_request(
                    f"{url}/v1/sync",
                    method="POST",
                    payload=payload,
                    token=token,
                    agent_id=cfg.default_agent_id,
                )
                if status >= 400:
                    _safe_print(f"error ({status}): {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
                    return 2
                _safe_print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else _format_sync_report(data))
                return 0

            open_db = _resolve_embedded_db_path(db, allow_create=False)
            cp_path = derive_checkpoint_path(db) if db != ":memory:" else None
            tracker = AgentActivityTracker(checkpoint_path=cp_path)
            with MemoryOS(
                db_path=open_db,
                cold_log=cfg.resolved_cold_log(open_db) if open_db != ":memory:" else None,
                config=ChronoConfig(token_budget=cfg.budget, strict_scope=cfg.strict_scope),
            ) as mem:
                report = sync_repo_files(
                    mem,
                    tracker=tracker,
                    repo_dir=repo_dir,
                    scope=args.scope,
                    budget=args.budget,
                    dry_run=args.dry_run,
                )
            _safe_print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else _format_sync_report(report))
            return 0

        if args.cmd == "handoff":
            if args.handoff_cmd == "save":
                return _handle_handoff_save(args, cfg)
            return _handle_handoff_resume(args, cfg)

        if args.cmd == "hook":
            return _handle_hook(args, cfg)

        if args.cmd == "service":
            eff_host = args.host or cfg.host
            eff_url = args.url or (f"http://{eff_host}:{args.port}" if (args.host or args.port != 7437) else cfg.base_url)
            eff_db = args.db or cfg.db_path
            if args.service_cmd == "install":
                report = install_service(
                    daemon_url=eff_url,
                    db_path=eff_db,
                    host=eff_host,
                    port=args.port,
                    dry_run=args.dry_run,
                )
            elif args.service_cmd == "status":
                report = service_status(daemon_url=eff_url)
            else:
                report = uninstall_service(dry_run=args.dry_run)
            _safe_print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0 if report.get("ok") else 1

        if args.cmd == "ui":
            ui_url = f"{(args.url or cfg.base_url).rstrip('/')}/ui"
            print(ui_url)
            if args.open:
                webbrowser.open(ui_url)
            return 0
    except SecretDetectedError as exc:
        print(f"error: secret_blocked ({', '.join(exc.rules)})", file=sys.stderr)
        return 2
    except (ValueError, ChronoHMGError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
