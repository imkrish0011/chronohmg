"""Guided CLI workflows for ``chronohmg setup`` and ``chronohmg switch <agent>``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..config import ChronoConfig
from ..mos import MemoryOS
from .auth import load_or_create_token, mask_platform_note, resolve_token_path
from .clients import AGENT_TARGETS, connect_clients
from .config import default_home_dir
from .doctor import format_doctor_report, run_doctor
from .harvester import build_session_brief, harvest_latest_for_repo
from .scope import detect_repo_root, detect_repo_scope, sanitize_scope

_AGENT_ALIASES: dict[str, str] = {
    "claude": "claude-code",
    "claude-code": "claude-code",
    "claude_code": "claude-code",
    "claudecode": "claude-code",
    "codex": "codex",
    "openai-codex": "codex",
    "opencode": "opencode",
    "open-code": "opencode",
    "cursor": "cursor",
    "antigravity": "antigravity",
    "agy": "antigravity",
    "claude-desktop": "claude-desktop",
    "claude_desktop": "claude-desktop",
}

_CANONICAL_TO_TARGET: dict[str, str] = {
    "claude-code": "claude_code",
    "claude-desktop": "claude_desktop",
    "cursor": "cursor",
    "opencode": "opencode",
    "antigravity": "antigravity",
    "codex": "codex",
}


def normalize_agent_alias(name: str) -> str:
    """Normalize a user-supplied coding agent name or alias to its canonical hyphenated ID.

    Args:
        name: Raw agent name such as ``claude``, ``claude_code``, ``codex``, or ``agy``.

    Returns:
        Canonical ID (e.g. ``claude-code``).

    Raises:
        ValueError: If ``name`` is not a recognized agent.
    """
    key = (name or "").strip().lower()
    canonical = _AGENT_ALIASES.get(key)
    if canonical is None:
        valid = ", ".join(sorted(_CANONICAL_TO_TARGET))
        raise ValueError(f"Unknown agent '{name}'. Choose one of: {valid}")
    return canonical


def _resolve_db_path(db_path: str | Path | None) -> str:
    if db_path is None or str(db_path) == ":memory:":
        return str(default_home_dir() / "brain.db")
    return str(Path(db_path).expanduser())


def _color_enabled(plain: bool) -> bool:
    import sys

    if plain or "NO_COLOR" in os.environ:
        return False
    return bool(sys.stdout.isatty())


def run_setup(
    *,
    daemon_url: str = "http://127.0.0.1:7437",
    db_path: str | Path | None = None,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    repo_dir: str | Path | None = None,
    targets: list[str] | tuple[str, ...] | None = None,
    dry_run: bool = False,
    install_hooks: bool = True,
    probe_mcp: bool = True,
) -> dict[str, Any]:
    """Run guided one-command ChronoHMG setup (token, DB, MCP configs, hooks, sync, doctor).

    Args:
        daemon_url: Local daemon HTTP URL written into client configs.
        db_path: SQLite brain database path (defaults to ``~/.chronohmg/brain.db``).
        home: Optional home directory override (used by isolated tests).
        platform_name: Optional OS platform override for config paths.
        appdata: Optional Windows ``APPDATA`` override.
        repo_dir: Optional repository root to sync ``AGENTS.md`` and Cursor rules.
        targets: Optional subset of ``AGENT_TARGETS``.
        dry_run: Preview every change without writing any file.
        install_hooks: Install all 5 verified Claude Code hooks when applicable.
        probe_mcp: Run an isolated MCP stdio smoketest during setup.

    Returns:
        Structured dict describing token, database, client connections, and doctor results.
    """
    resolved_db = _resolve_db_path(db_path)
    tok_path = resolve_token_path(resolved_db)
    tok_info: dict[str, Any]
    if dry_run:
        tok_info = {
            "path": str(tok_path),
            "exists": tok_path.is_file(),
            "action": "keep" if tok_path.is_file() else "would_create",
            "permissions": mask_platform_note(),
        }
    else:
        _, created_path = load_or_create_token(resolved_db)
        tok_info = {
            "path": str(created_path or tok_path),
            "exists": True,
            "action": "ready",
            "permissions": mask_platform_note(),
        }

    db_file = Path(resolved_db)
    db_action = "keep" if db_file.is_file() else ("would_create" if dry_run else "initialized")
    if not dry_run:
        db_file.parent.mkdir(parents=True, exist_ok=True)
        with MemoryOS(db_path=resolved_db, config=ChronoConfig()):
            pass

    repo_root = detect_repo_root(repo_dir) if repo_dir is not None else detect_repo_root()
    selected = list(targets) if targets else list(AGENT_TARGETS)
    connect_rep = connect_clients(
        daemon_url=daemon_url,
        db_path=resolved_db,
        targets=selected,
        repo_dir=repo_root,
        home=home,
        platform_name=platform_name,
        appdata=appdata,
        dry_run=dry_run,
        install_hooks=install_hooks,
        install_git_hook=False,
        probe_mcp=probe_mcp,
    )
    doctor_rep = run_doctor(
        daemon_url=daemon_url,
        db_path=resolved_db,
        home=home,
        platform_name=platform_name,
        appdata=appdata,
        repo_dir=repo_root,
        probe_mcp=False,
    )
    return {
        "ok": bool(connect_rep.get("ok")) and bool(doctor_rep.get("ok")),
        "dry_run": dry_run,
        "daemon_url": daemon_url,
        "db_path": resolved_db,
        "db_action": db_action,
        "token": tok_info,
        "repo_root": str(repo_root) if repo_root else None,
        "connect": connect_rep,
        "doctor": doctor_rep,
        "next_command": "chronohmg up",
    }


def run_switch(
    agent: str,
    *,
    daemon_url: str = "http://127.0.0.1:7437",
    db_path: str | Path | None = None,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    repo_dir: str | Path | None = None,
    scope: str | None = None,
    budget: int = 480,
    connect_target: bool = True,
) -> dict[str, Any]:
    """Harvest the newest repo session, build a budgeted resume brief, and prepare ``agent``.

    Args:
        agent: Target coding agent name or alias (e.g. ``codex``, ``claude``, ``cursor``).
        daemon_url: Local daemon HTTP URL used if connecting the target client.
        db_path: SQLite brain database path.
        home: Optional home directory override (used by isolated tests).
        platform_name: Optional OS platform override for config paths.
        appdata: Optional Windows ``APPDATA`` override.
        repo_dir: Repository directory (defaults to current working directory).
        scope: Optional explicit namespace scope override.
        budget: Hard token ceiling for the rendered resume brief.
        connect_target: Ensure the target agent's MCP entry is installed (no prompt/overwrite).

    Returns:
        Structured dict with ``target_agent``, ``scope``, ``harvest``, ``brief``, and ``connect``.
    """
    canonical = normalize_agent_alias(agent)
    target_key = _CANONICAL_TO_TARGET[canonical]
    resolved_db = _resolve_db_path(db_path)
    root = detect_repo_root(repo_dir or os.getcwd()) or Path(repo_dir or os.getcwd()).resolve()
    eff_scope = sanitize_scope(scope) if scope else detect_repo_scope(root)

    Path(resolved_db).parent.mkdir(parents=True, exist_ok=True)
    with MemoryOS(db_path=resolved_db, config=ChronoConfig()) as mem:
        harvest_rep = harvest_latest_for_repo(
            root,
            db_path=resolved_db,
            home=home,
            scope=eff_scope,
            store=mem.store,
        )
        brief = build_session_brief(
            mem,
            scope=eff_scope,
            next_agent=canonical,
            budget=budget,
            store=mem.store,
        )

    connect_rep: dict[str, Any] | None = None
    if connect_target:
        connect_rep = connect_clients(
            daemon_url=daemon_url,
            db_path=resolved_db,
            targets=[target_key],
            repo_dir=None,
            home=home,
            platform_name=platform_name,
            appdata=appdata,
            dry_run=False,
            install_hooks=(target_key == "claude_code"),
            install_git_hook=False,
            probe_mcp=False,
        )

    return {
        "ok": True if connect_rep is None else bool(connect_rep.get("ok")),
        "target_agent": canonical,
        "scope": eff_scope,
        "repo_root": str(root),
        "db_path": resolved_db,
        "harvest": harvest_rep,
        "brief": brief,
        "connect": connect_rep,
        "next_action": f"Open {canonical} in {root} — ChronoHMG context is ready ({brief['tokens_used']}/{brief['budget']} tok).",
    }


def format_setup_report(report: dict[str, Any], *, plain: bool = False) -> str:
    """Format :func:`run_setup` output cleanly with ANSI color or plain fallback."""
    color = _color_enabled(plain)
    accent = "\x1b[38;5;202m" if color else ""
    ok_c = "\x1b[32m" if color else ""
    dim = "\x1b[2m" if color else ""
    reset = "\x1b[0m" if color else ""

    mode = "DRY RUN" if report.get("dry_run") else "READY"
    lines = [
        f"{accent}ChronoHMG Setup{reset} [{ok_c}{mode}{reset}]",
        f"  DB     : {report.get('db_path')} ({report.get('db_action')})",
        f"  Token  : {report['token']['path']} ({report['token']['action']}, {report['token']['permissions']})",
        f"  Repo   : {report.get('repo_root') or '(not inside a git repo — AGENTS.md sync skipped)'}",
    ]
    conn = report.get("connect") or {}
    clients = conn.get("clients") or {}
    if clients:
        lines.append("  Clients:")
        for key, info in clients.items():
            lines.append(f"    {key:<15s} {info.get('status', '?')}")
    hooks_info = conn.get("claude_code_hooks")
    if isinstance(hooks_info, dict):
        lines.append(f"  Hooks  : claude_code {hooks_info.get('status', '?')}")
    lines.append("")
    lines.append(format_doctor_report(report["doctor"], use_color=color))
    lines.append("")
    lines.append(f"{dim}Next:{reset} {report.get('next_command', 'chronohmg up')}")
    return "\n".join(lines)


def format_switch_report(report: dict[str, Any], *, plain: bool = False) -> str:
    """Format :func:`run_switch` output showing harvested source, brief preview, and next action."""
    color = _color_enabled(plain)
    accent = "\x1b[38;5;202m" if color else ""
    ok_c = "\x1b[32m" if color else ""
    warn_c = "\x1b[33m" if color else ""
    reset = "\x1b[0m" if color else ""

    harvest = report.get("harvest") or {}
    src = harvest.get("agent_id") or "none"
    found = bool(harvest.get("found"))
    brief = report.get("brief") or {}
    status_str = f"{ok_c}harvested {src}{reset}" if found else f"{warn_c}no local transcript found{reset}"

    lines = [
        f"{accent}ChronoHMG Switch -> {report.get('target_agent')}{reset}  ({report.get('scope')})",
        f"  Source : {status_str}",
        f"  Budget : {brief.get('tokens_used', 0)} / {brief.get('budget', 0)} tokens",
    ]
    conn = report.get("connect")
    if isinstance(conn, dict):
        c_items = conn.get("clients") or {}
        if c_items:
            first_st = next(iter(c_items.values())).get("status", "?")
            lines.append(f"  Target : {first_st}")
    lines.append("-" * 68)
    lines.append(str(brief.get("prompt", "")))
    lines.append("-" * 68)
    lines.append(str(report.get("next_action", "")))
    return "\n".join(lines)
