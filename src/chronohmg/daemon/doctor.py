"""Read-only diagnostics (``chronohmgd doctor``) for Python, daemon, WAL, archive, IDEs, and repo sync."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any
import urllib.error
import urllib.request

from ..store import GENESIS_HASH
from .auth import mask_platform_note, resolve_token_path
from .clients import (
    CODEX_BLOCK_END,
    CODEX_BLOCK_START,
    agent_config_paths,
    is_script_on_path,
    run_mcp_stdio_smoketest,
)
from .config import DaemonConfig, default_home_dir
from .scope import detect_repo_root
from .sync import MANAGED_END, MANAGED_START
from .tracker import db_footprint, derive_checkpoint_path


def _check_entry(
    check_id: str,
    label: str,
    status: str,
    detail: str,
    hint: str | None = None,
) -> dict[str, Any]:
    return {"id": check_id, "label": label, "status": status, "detail": detail, "hint": hint}


def _verify_cold_archive_readonly(cold_path: Path | None) -> tuple[bool, int, str]:
    """Read-only SHA-256 chain check matching :meth:`HMGStore.verify_cold_archive`."""
    if cold_path is None or not cold_path.exists():
        return True, 0, "no cold archive yet"
    prev = GENESIS_HASH
    count = 0
    try:
        with cold_path.open("r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    return False, count, f"corrupt JSON at line {lineno}: {exc}"
                if not isinstance(rec, dict):
                    return False, count, f"non-object record at line {lineno}"
                claimed_hash = rec.pop("hash", None)
                if rec.get("prev_hash") != prev:
                    return False, count, f"broken prev_hash link at line {lineno}"
                canonical = json.dumps(rec, sort_keys=True, separators=(",", ":"))
                expected = hashlib.sha256((prev + "|" + canonical).encode("utf-8")).hexdigest()
                if claimed_hash != expected:
                    return False, count, f"hash mismatch at line {lineno}"
                prev = claimed_hash
                count += 1
    except OSError as exc:
        return False, count, f"read error: {exc}"
    return True, count, "ok"


def _inspect_sqlite_readonly(db_file: Path) -> tuple[str, str, str | None]:
    """Inspect an existing SQLite DB read-only. Returns ``(integrity, journal_mode, embed_model_id)``."""
    uri = db_file.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    try:
        qc_row = conn.execute("PRAGMA quick_check;").fetchone()
        integrity = str(qc_row[0]) if qc_row else "unknown"
        jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
        journal_mode = str(jm_row[0]).lower() if jm_row else "unknown"
        embed_model: str | None = None
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'embed_model_id'").fetchone()
            if row:
                embed_model = str(row[0])
        except sqlite3.Error:
            embed_model = None
        return integrity, journal_mode, embed_model
    finally:
        conn.close()


def _probe_daemon(daemon_url: str, *, token: str | None = None) -> tuple[bool, str]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{daemon_url.rstrip('/')}/health", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if resp.status == 200 and isinstance(data, dict) and data.get("ok") is True:
                return True, f"v{data.get('version', '?')} uptime={data.get('uptime_sec', '?')}s"
            return False, f"unexpected response status={resp.status}"
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        return False, str(exc)


def _uses_python_module(command: Any, args: Any = None) -> bool:
    if isinstance(command, list):
        joined = " ".join(str(x) for x in command)
        return "chronohmg.daemon.cli" in joined
    if isinstance(command, str) and isinstance(args, list):
        return "chronohmg.daemon.cli" in " ".join(str(x) for x in args)
    return False


def _inspect_json_client(name: str, path: Path, *, is_opencode: bool = False) -> dict[str, Any]:
    if not path.exists():
        return _check_entry(f"client:{name}", f"Client {name}", "warn", f"missing ({path})", "Run: chronohmgd connect")
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
    except (OSError, json.JSONDecodeError) as exc:
        return _check_entry(
            f"client:{name}",
            f"Client {name}",
            "fail",
            f"corrupt JSON at {path}: {exc}",
            "Fix JSON syntax manually; chronohmgd connect refuses to overwrite corrupt files.",
        )
    if not isinstance(data, dict):
        return _check_entry(f"client:{name}", f"Client {name}", "fail", f"JSON root is not an object ({path})")

    if is_opencode:
        section = data.get("mcp")
        if not isinstance(section, dict) or not isinstance(section.get("chronohmg"), dict):
            return _check_entry(
                f"client:{name}",
                f"Client {name}",
                "warn",
                f"not configured ({path})",
                "Run: chronohmgd connect --targets opencode",
            )
        entry = section["chronohmg"]
        if _uses_python_module(entry.get("command")):
            return _check_entry(f"client:{name}", f"Client {name}", "ok", f"connected ({path})")
        return _check_entry(
            f"client:{name}",
            f"Client {name}",
            "warn",
            f"legacy/non-module command ({path})",
            "Run: chronohmgd connect --targets opencode",
        )

    section = data.get("mcpServers")
    if not isinstance(section, dict) or not isinstance(section.get("chronohmg"), dict):
        return _check_entry(
            f"client:{name}",
            f"Client {name}",
            "warn",
            f"not configured ({path})",
            f"Run: chronohmgd connect --targets {name}",
        )
    entry = section["chronohmg"]
    if _uses_python_module(entry.get("command"), entry.get("args")):
        return _check_entry(f"client:{name}", f"Client {name}", "ok", f"connected ({path})")
    return _check_entry(
        f"client:{name}",
        f"Client {name}",
        "warn",
        f"command uses bare script or unknown entrypoint ({path})",
        f"Run: chronohmgd connect --targets {name}",
    )


def _inspect_claude_hooks(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _check_entry(
            "client:claude_code_hooks",
            "Claude Code hooks",
            "warn",
            f"missing ({path})",
            "Run: chronohmgd connect --targets claude_code",
        )
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw) if raw.strip() else {}
    except (OSError, json.JSONDecodeError) as exc:
        return _check_entry(
            "client:claude_code_hooks",
            "Claude Code hooks",
            "fail",
            f"corrupt JSON at {path}: {exc}",
            "Fix JSON syntax manually before re-running chronohmgd connect.",
        )
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return _check_entry(
            "client:claude_code_hooks",
            "Claude Code hooks",
            "warn",
            f"hooks not configured ({path})",
            "Run: chronohmgd connect --targets claude_code",
        )
    required_events = ("SessionStart", "UserPromptSubmit", "PreCompact", "Stop", "StopFailure")
    missing = [ev for ev in required_events if "chronohmg.daemon.cli" not in json.dumps(hooks.get(ev, []))]
    if not missing:
        return _check_entry(
            "client:claude_code_hooks",
            "Claude Code hooks",
            "ok",
            f"All 5 hooks installed ({path})",
        )
    return _check_entry(
        "client:claude_code_hooks",
        "Claude Code hooks",
        "warn",
        f"missing hooks: {', '.join(missing)}",
        "Run: chronohmg setup (or chronohmgd connect --targets claude_code)",
    )


def _inspect_codex_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _check_entry("client:codex", "Client codex", "warn", f"missing ({path})", "Run: chronohmgd connect --targets codex")
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _check_entry("client:codex", "Client codex", "fail", f"read error ({path}): {exc}")
    if CODEX_BLOCK_START in content and CODEX_BLOCK_END in content:
        if "chronohmg.daemon.cli" in content:
            return _check_entry("client:codex", "Client codex", "ok", f"connected ({path})")
        return _check_entry(
            "client:codex",
            "Client codex",
            "warn",
            f"managed block present without python -m command ({path})",
            "Run: chronohmgd connect --targets codex",
        )
    return _check_entry(
        "client:codex",
        "Client codex",
        "warn",
        f"not configured ({path})",
        "Run: chronohmgd connect --targets codex",
    )


def _inspect_repo_sync(repo_root: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    agents_md = repo_root / "AGENTS.md"
    if not agents_md.exists():
        out.append(_check_entry("repo:agents_md", "Repo AGENTS.md", "warn", f"missing ({agents_md})", "Run: chronohmgd sync"))
    else:
        txt = agents_md.read_text(encoding="utf-8", errors="replace")
        if MANAGED_START in txt and MANAGED_END in txt:
            out.append(_check_entry("repo:agents_md", "Repo AGENTS.md", "ok", f"managed block synced ({agents_md})"))
        else:
            out.append(_check_entry("repo:agents_md", "Repo AGENTS.md", "warn", f"exists without ChronoHMG block ({agents_md})", "Run: chronohmgd sync"))

    cursor_rule = repo_root / ".cursor" / "rules" / "chronohmg.mdc"
    if not cursor_rule.exists():
        out.append(_check_entry("repo:cursor_rule", "Repo Cursor rule", "warn", f"missing ({cursor_rule})", "Run: chronohmgd sync"))
    else:
        txt = cursor_rule.read_text(encoding="utf-8", errors="replace")
        if MANAGED_START in txt and "alwaysApply: true" in txt:
            out.append(_check_entry("repo:cursor_rule", "Repo Cursor rule", "ok", f"synced ({cursor_rule})"))
        else:
            out.append(_check_entry("repo:cursor_rule", "Repo Cursor rule", "warn", f"incomplete rule ({cursor_rule})", "Run: chronohmgd sync"))
    return out


def detect_configured_clients(
    *,
    home: Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
) -> list[str]:
    """Return canonical hyphenated IDs of coding agents configured for ChronoHMG on disk.

    Args:
        home: Optional override for the user home directory.
        platform_name: Optional override for ``sys.platform`` detection.
        appdata: Optional override for Windows ``APPDATA``.

    Returns:
        Sorted-order list of configured client IDs (e.g. ``["antigravity", "opencode"]``).
    """
    paths = agent_config_paths(home=home, platform_name=platform_name, appdata=appdata)
    configured: list[str] = []
    for name in ("claude_code", "claude_desktop", "cursor", "antigravity"):
        if _inspect_json_client(name, paths[name], is_opencode=False)["status"] == "ok":
            configured.append(name.replace("_", "-"))
    if _inspect_json_client("opencode", paths["opencode"], is_opencode=True)["status"] == "ok":
        configured.append("opencode")
    if _inspect_codex_toml(paths["codex"])["status"] == "ok":
        configured.append("codex")
    return configured


def run_doctor(
    *,
    daemon_url: str = "http://127.0.0.1:7437",
    db_path: str | None = None,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    repo_dir: str | Path | None = None,
    token: str | None = None,
    probe_mcp: bool = False,
) -> dict[str, Any]:
    """Run read-only health diagnostics across runtime, storage, archives, IDE configs, and repo sync."""
    resolved_db = db_path or str(default_home_dir() / "brain.db")
    cfg = DaemonConfig(db_path=resolved_db)
    cold_log = cfg.resolved_cold_log(resolved_db)
    cp_path = derive_checkpoint_path(resolved_db)
    footprint = db_footprint(resolved_db, cold_log=cold_log, checkpoint_path=cp_path)

    checks: list[dict[str, Any]] = []

    # 1. Python runtime
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 10)
    checks.append(
        _check_entry(
            "python",
            "Python runtime",
            "ok" if py_ok else "fail",
            f"Python {py_ver} ({sys.executable})",
            None if py_ok else "Upgrade to Python 3.10+.",
        )
    )

    # 2. chronohmgd on PATH
    on_path, found_path = is_script_on_path("chronohmgd")
    if on_path:
        checks.append(_check_entry("path_script", "chronohmgd on PATH", "ok", str(found_path)))
    else:
        scripts_dir = Path(sys.executable).parent / ("Scripts" if os.name == "nt" else "bin")
        checks.append(
            _check_entry(
                "path_script",
                "chronohmgd on PATH",
                "warn",
                "chronohmgd executable not found on PATH",
                f'Use "{sys.executable} -m chronohmg.daemon.cli ..." (always works) or add "{scripts_dir}" to PATH.',
            )
        )

    # 3. Daemon reachability
    alive, daemon_detail = _probe_daemon(daemon_url, token=token)
    if alive:
        checks.append(_check_entry("daemon", "Daemon /health", "ok", f"{daemon_url} ({daemon_detail})"))
    else:
        checks.append(
            _check_entry(
                "daemon",
                "Daemon /health",
                "warn",
                f"unreachable at {daemon_url} ({daemon_detail}); embedded WAL fallback active",
                "Start with: python -m chronohmg.daemon.cli serve (or: service install)",
            )
        )

    # 3b. Local daemon auth token (owner-only permissions)
    if resolved_db == ":memory:":
        checks.append(_check_entry("auth_token", "Daemon auth token", "ok", "ephemeral in-memory token"))
    else:
        tok_path = resolve_token_path(resolved_db)
        if tok_path.is_file():
            checks.append(
                _check_entry(
                    "auth_token",
                    "Daemon auth token",
                    "ok",
                    f"present ({tok_path}, {mask_platform_note()})",
                )
            )
        else:
            checks.append(
                _check_entry(
                    "auth_token",
                    "Daemon auth token",
                    "warn",
                    f"not created yet ({tok_path})",
                    "Run: chronohmg setup (or start the daemon with: chronohmg up)",
                )
            )

    # 4. SQLite WAL DB
    embed_model: str = "hash"
    if resolved_db == ":memory:":
        checks.append(_check_entry("sqlite_wal", "SQLite WAL DB", "ok", ":memory: mode"))
    else:
        db_file = Path(resolved_db).expanduser()
        if not db_file.exists():
            checks.append(
                _check_entry(
                    "sqlite_wal",
                    "SQLite WAL DB",
                    "warn",
                    f"not created yet ({db_file})",
                    "Will be initialized automatically on first ingest or handoff save.",
                )
            )
        else:
            try:
                integrity, journal_mode, found_embed = _inspect_sqlite_readonly(db_file)
                if found_embed:
                    embed_model = found_embed
                db_kb = round(footprint["db_bytes"] / 1024.0, 1)
                wal_kb = round(footprint["wal_bytes"] / 1024.0, 1)
                st = "ok" if integrity == "ok" else "fail"
                checks.append(
                    _check_entry(
                        "sqlite_wal",
                        "SQLite WAL DB",
                        st,
                        f"{db_file} integrity={integrity} mode={journal_mode} db={db_kb}KB wal={wal_kb}KB",
                        None if st == "ok" else "Back up and inspect SQLite database integrity.",
                    )
                )
            except sqlite3.Error as exc:
                checks.append(_check_entry("sqlite_wal", "SQLite WAL DB", "fail", f"SQLite error on {db_file}: {exc}"))

    # 5. Cold archive SHA-256 chain
    cold_path = Path(cold_log) if cold_log else None
    arch_ok, arch_count, arch_msg = _verify_cold_archive_readonly(cold_path)
    checks.append(
        _check_entry(
            "cold_archive",
            "Cold archive chain",
            "ok" if arch_ok else "fail",
            f"{arch_count} record(s): {arch_msg}",
            None if arch_ok else "Archive SHA-256 chain verification failed; inspect archive.jsonl.",
        )
    )

    # 6. Embedder backend note
    is_hash = embed_model.startswith("hash")
    checks.append(
        _check_entry(
            "embedder",
            "Embedding backend",
            "ok",
            f"{embed_model}" + (" (zero-dep stdlib default)" if is_hash else " (semantic backend)"),
            "Optional upgrade: install chronohmg[st] (sentence-transformers), chronohmg[embed] (fastembed), or configure Ollama/OpenAI-compat embedder."
            if is_hash
            else None,
        )
    )

    # 7. IDE configs
    paths = agent_config_paths(home=home, platform_name=platform_name, appdata=appdata)
    for name in ("claude_code", "claude_desktop", "cursor", "antigravity"):
        checks.append(_inspect_json_client(name, paths[name], is_opencode=False))
    checks.append(_inspect_claude_hooks(paths["claude_code_settings"]))
    checks.append(_inspect_json_client("opencode", paths["opencode"], is_opencode=True))
    checks.append(_inspect_codex_toml(paths["codex"]))

    # 8. Repo sync files
    repo_root = Path(repo_dir).resolve() if repo_dir is not None else detect_repo_root()
    if repo_root is not None:
        checks.extend(_inspect_repo_sync(repo_root))

    # 9. Optional real MCP stdio probe
    if probe_mcp:
        probe = run_mcp_stdio_smoketest()
        checks.append(
            _check_entry(
                "mcp_probe",
                "MCP stdio smoketest",
                "ok" if probe.get("ok") else "fail",
                f"tools={probe.get('tools_count', 0)} roundtrip={probe.get('roundtrip_verified', False)}"
                if probe.get("ok")
                else f"failed: {probe.get('error')}",
                None if probe.get("ok") else "Run python -m chronohmg.daemon.cli mcp --standalone and inspect stderr.",
            )
        )

    passed = sum(1 for c in checks if c["status"] == "ok")
    warnings = sum(1 for c in checks if c["status"] == "warn")
    failures = sum(1 for c in checks if c["status"] == "fail")
    return {
        "ok": failures == 0,
        "daemon_url": daemon_url,
        "db_path": resolved_db,
        "footprint": footprint,
        "passed": passed,
        "warnings": warnings,
        "failures": failures,
        "checks": checks,
    }


def format_doctor_report(report: dict[str, Any], *, use_color: bool = True) -> str:
    """Render a concise terminal report from :func:`run_doctor` output."""
    color = use_color and ("NO_COLOR" not in os.environ)
    codes = {"ok": "\x1b[32m", "warn": "\x1b[33m", "fail": "\x1b[31m"}
    reset = "\x1b[0m"
    labels = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}

    lines: list[str] = [
        f"ChronoHMG Doctor - daemon={report.get('daemon_url')} db={report.get('db_path')}",
        "-" * 72,
    ]
    for chk in report.get("checks", []):
        st = str(chk.get("status", "warn"))
        badge = labels.get(st, "[WARN]")
        if color and st in codes:
            badge = f"{codes[st]}{badge}{reset}"
        lines.append(f"{badge} {chk.get('label')}: {chk.get('detail')}")
        hint = chk.get("hint")
        if hint:
            lines.append(f"       -> {hint}")
    lines.append("-" * 72)
    lines.append(
        f"Summary: {report.get('passed', 0)} ok, {report.get('warnings', 0)} warn, {report.get('failures', 0)} fail"
    )
    return "\n".join(lines)
