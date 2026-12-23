"""Zero-friction auto-connector, config generator, and MCP subprocess probe for 6 coding agents.

All generated commands invoke ``[sys.executable, "-m", "chronohmg.daemon.cli", ...]``
by default so IDEs work reliably even when ``chronohmgd.exe`` is not on ``PATH``
(especially common with user-level Python installs on Windows).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..config import ChronoConfig
from ..mos import MemoryOS

AGENT_TARGETS: tuple[str, ...] = (
    "claude_code",
    "claude_desktop",
    "cursor",
    "opencode",
    "antigravity",
    "codex",
)

CODEX_BLOCK_START = "# chronohmg:start"
CODEX_BLOCK_END = "# chronohmg:end"

_TARGET_AGENT_IDS: dict[str, str] = {
    "claude_code": "claude-code",
    "claude_desktop": "claude-desktop",
    "cursor": "cursor",
    "opencode": "opencode",
    "antigravity": "antigravity",
    "codex": "codex",
}


def _normalize_platform(platform_name: str | None = None) -> str:
    raw = (platform_name if platform_name is not None else sys.platform).lower()
    if raw.startswith("win") or raw == "nt":
        return "windows"
    if raw == "darwin" or raw.startswith("mac"):
        return "macos"
    return "linux"


def _quote_shell_command(argv: list[str], *, platform_name: str | None = None) -> str:
    plat = _normalize_platform(platform_name)
    if plat == "windows":
        return subprocess.list2cmdline(argv)
    return " ".join(shlex.quote(a) for a in argv)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _backup_file(path: Path) -> Path:
    backup = path.with_name(f"{path.name}.chronohmg.bak")
    shutil.copy2(path, backup)
    return backup


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def resolve_mcp_command(
    daemon_url: str,
    db_path: str,
    *,
    agent_id: str | None = None,
    scope: str | None = None,
    executable: str | None = None,
    use_python_module: bool = True,
) -> list[str]:
    """Return the exact argv launching ChronoHMG's MCP server without relying on ``PATH``."""
    if use_python_module:
        cmd = [executable or sys.executable, "-m", "chronohmg.daemon.cli", "mcp", "--url", daemon_url, "--db", db_path]
    else:
        cmd = ["chronohmgd", "mcp", "--url", daemon_url, "--db", db_path]
    if agent_id:
        cmd.extend(["--agent-id", agent_id])
    if scope:
        cmd.extend(["--scope", scope])
    return cmd


def resolve_hook_command(
    hook_name: str,
    *,
    daemon_url: str,
    db_path: str,
    agent_id: str | None = None,
    executable: str | None = None,
) -> list[str]:
    """Return the exact argv launching a ChronoHMG IDE hook handler."""
    cmd = [executable or sys.executable, "-m", "chronohmg.daemon.cli", "hook", hook_name, "--url", daemon_url, "--db", db_path]
    if agent_id:
        cmd.extend(["--agent-id", agent_id])
    return cmd


def is_script_on_path(script_name: str = "chronohmgd") -> tuple[bool, str | None]:
    """Check whether ``script_name`` resolves on the current ``PATH``."""
    found = shutil.which(script_name)
    return (found is not None, found)


def agent_config_paths(
    *,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
) -> dict[str, Path]:
    """Return OS-accurate config paths for all 6 supported coding agents plus Claude hooks."""
    plat = _normalize_platform(platform_name)
    base = Path(home).expanduser() if home is not None else Path.home()

    if plat == "windows":
        if appdata is not None:
            roaming = Path(appdata)
        elif home is not None:
            roaming = base / "AppData" / "Roaming"
        else:
            env_appdata = os.environ.get("APPDATA")
            roaming = Path(env_appdata) if env_appdata else (base / "AppData" / "Roaming")
        desktop_cfg = roaming / "Claude" / "claude_desktop_config.json"
    elif plat == "macos":
        desktop_cfg = base / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        desktop_cfg = base / ".config" / "Claude" / "claude_desktop_config.json"

    return {
        "claude_code": base / ".claude.json",
        "claude_code_settings": base / ".claude" / "settings.json",
        "claude_desktop": desktop_cfg,
        "cursor": base / ".cursor" / "mcp.json",
        "opencode": base / ".config" / "opencode" / "opencode.json",
        "antigravity": base / ".gemini" / "antigravity" / "mcp_config.json",
        "codex": base / ".codex" / "config.toml",
    }


def build_codex_toml_block(cmd: list[str]) -> str:
    """Render the idempotent TOML MCP block for ``~/.codex/config.toml``."""
    args_toml = ", ".join(_toml_string(a) for a in cmd[1:])
    return "\n".join(
        [
            CODEX_BLOCK_START,
            "[mcp_servers.chronohmg]",
            f"command = {_toml_string(cmd[0])}",
            f"args = [{args_toml}]",
            "startup_timeout_sec = 15",
            "tool_timeout_sec = 30",
            CODEX_BLOCK_END,
        ]
    )


def merge_codex_toml(existing: str, block: str) -> str:
    """Insert or replace the ChronoHMG managed block inside a Codex ``config.toml`` string."""
    start_idx = existing.find(CODEX_BLOCK_START)
    end_idx = existing.find(CODEX_BLOCK_END)
    if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
        end_pos = end_idx + len(CODEX_BLOCK_END)
        prefix = existing[:start_idx]
        suffix = existing[end_pos:]
        return f"{prefix}{block}{suffix}"
    if not existing.strip():
        return block + "\n"
    sep = "\n\n" if not existing.endswith("\n\n") else ""
    if existing.endswith("\n") and not existing.endswith("\n\n"):
        sep = "\n"
    return f"{existing}{sep}{block}\n"


def build_all_ide_configs(
    daemon_url: str,
    db_path: str,
    *,
    use_python_module: bool = True,
    executable: str | None = None,
) -> dict[str, Any]:
    """Build ready-to-use MCP configuration snippets for all 6 supported coding agents."""
    configs: dict[str, Any] = {}
    for target in ("claude_code", "claude_desktop", "cursor", "antigravity"):
        cmd = resolve_mcp_command(
            daemon_url,
            db_path,
            agent_id=_TARGET_AGENT_IDS[target],
            executable=executable,
            use_python_module=use_python_module,
        )
        configs[target] = {"mcpServers": {"chronohmg": {"command": cmd[0], "args": cmd[1:]}}}

    oc_cmd = resolve_mcp_command(
        daemon_url,
        db_path,
        agent_id=_TARGET_AGENT_IDS["opencode"],
        executable=executable,
        use_python_module=use_python_module,
    )
    configs["opencode"] = {
        "mcp": {
            "chronohmg": {
                "type": "local",
                "command": oc_cmd,
                "enabled": True,
            }
        }
    }

    codex_cmd = resolve_mcp_command(
        daemon_url,
        db_path,
        agent_id=_TARGET_AGENT_IDS["codex"],
        executable=executable,
        use_python_module=use_python_module,
    )
    configs["codex"] = build_codex_toml_block(codex_cmd)
    return configs


def _load_json_object(path: Path) -> tuple[dict[str, Any] | None, bool, str | None]:
    """Load an existing JSON object safely. Returns ``(data, existed, error)``."""
    if not path.exists():
        return {}, False, None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, True, f"read error: {exc}"
    if not raw.strip():
        return {}, True, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, True, f"invalid JSON: {exc}"
    if not isinstance(parsed, dict):
        return None, True, "JSON root must be an object"
    return parsed, True, None


def _merge_json_mcp_file(
    path: Path,
    *,
    section_key: str,
    entry_value: dict[str, Any],
    dry_run: bool,
) -> dict[str, Any]:
    existing, existed, err = _load_json_object(path)
    if err is not None or existing is None:
        return {"path": str(path), "status": "error_corrupt_json", "error": err or "corrupt JSON"}

    section = existing.get(section_key)
    if section is None:
        section = {}
    elif not isinstance(section, dict):
        return {
            "path": str(path),
            "status": "error_corrupt_json",
            "error": f"existing '{section_key}' key is not a JSON object",
        }

    if section.get("chronohmg") == entry_value:
        return {"path": str(path), "status": "unchanged", "backup": None}

    updated = dict(existing)
    updated_section = dict(section)
    updated_section["chronohmg"] = entry_value
    updated[section_key] = updated_section
    serialized = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"

    if dry_run:
        return {
            "path": str(path),
            "status": "would_update" if existed else "would_create",
            "backup": None,
            "preview": updated[section_key]["chronohmg"],
        }

    backup_path: str | None = None
    if existed:
        backup_path = str(_backup_file(path))
    _atomic_write_text(path, serialized)
    return {
        "path": str(path),
        "status": "updated" if existed else "created",
        "backup": backup_path,
    }


def _is_chronohmg_hook_group(group: Any, hook_name: str) -> bool:
    if not isinstance(group, dict):
        return False
    hooks_list = group.get("hooks")
    if not isinstance(hooks_list, list):
        return False
    for item in hooks_list:
        if not isinstance(item, dict):
            continue
        cmd = str(item.get("command", ""))
        if "chronohmg.daemon.cli" in cmd and "hook" in cmd and hook_name in cmd:
            return True
    return False


def _merge_claude_hooks(
    path: Path,
    *,
    daemon_url: str,
    db_path: str,
    executable: str | None = None,
    platform_name: str | None = None,
    dry_run: bool,
) -> dict[str, Any]:
    existing, existed, err = _load_json_object(path)
    if err is not None or existing is None:
        return {"path": str(path), "status": "error_corrupt_json", "error": err or "corrupt JSON"}

    hooks = existing.get("hooks")
    if hooks is None:
        hooks = {}
    elif not isinstance(hooks, dict):
        return {
            "path": str(path),
            "status": "error_corrupt_json",
            "error": "existing 'hooks' key is not a JSON object",
        }

    updated = dict(existing)
    updated_hooks = dict(hooks)
    changed = False

    for event_name, hook_cli_name in (
        ("SessionStart", "session-start"),
        ("UserPromptSubmit", "user-prompt-submit"),
        ("PreCompact", "pre-compact"),
        ("Stop", "stop"),
        ("StopFailure", "stop-failure"),
    ):
        cmd_argv = resolve_hook_command(
            hook_cli_name,
            daemon_url=daemon_url,
            db_path=db_path,
            agent_id="claude-code",
            executable=executable,
        )
        new_group = {
            "matcher": "",
            "hooks": [
                {
                    "type": "command",
                    "command": _quote_shell_command(cmd_argv, platform_name=platform_name),
                }
            ],
        }
        raw_list = updated_hooks.get(event_name)
        if raw_list is None:
            current_list: list[Any] = []
        elif not isinstance(raw_list, list):
            return {
                "path": str(path),
                "status": "error_corrupt_json",
                "error": f"existing 'hooks.{event_name}' key is not a JSON array",
            }
        else:
            current_list = list(raw_list)

        preserved = [g for g in current_list if not _is_chronohmg_hook_group(g, hook_cli_name)]
        next_list = preserved + [new_group]
        if next_list != current_list:
            updated_hooks[event_name] = next_list
            changed = True

    if not changed:
        return {"path": str(path), "status": "unchanged", "backup": None}

    updated["hooks"] = updated_hooks
    serialized = json.dumps(updated, indent=2, ensure_ascii=False) + "\n"
    if dry_run:
        return {"path": str(path), "status": "would_update" if existed else "would_create", "backup": None}

    backup_path: str | None = None
    if existed:
        backup_path = str(_backup_file(path))
    _atomic_write_text(path, serialized)
    return {"path": str(path), "status": "updated" if existed else "created", "backup": backup_path}


def _merge_codex_file(path: Path, *, block: str, dry_run: bool) -> dict[str, Any]:
    existed = path.exists()
    existing = ""
    if existed:
        try:
            existing = path.read_text(encoding="utf-8")
        except OSError as exc:
            return {"path": str(path), "status": "error_io", "error": str(exc)}

    merged = merge_codex_toml(existing, block)
    if existed and merged == existing:
        return {"path": str(path), "status": "unchanged", "backup": None}

    if dry_run:
        return {"path": str(path), "status": "would_update" if existed else "would_create", "backup": None, "preview": block}

    backup_path: str | None = None
    if existed:
        backup_path = str(_backup_file(path))
    _atomic_write_text(path, merged)
    return {"path": str(path), "status": "updated" if existed else "created", "backup": backup_path}


def _send_rpc(proc: subprocess.Popen[bytes], payload: dict[str, Any]) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    proc.stdin.write(raw)
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        raise RuntimeError(f"MCP subprocess closed stdout prematurely (stderr={stderr_out.strip()})")
    parsed = json.loads(line.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise RuntimeError(f"MCP subprocess emitted non-object JSON line: {parsed!r}")
    return parsed


def run_mcp_stdio_smoketest(*, timeout: float = 15.0, executable: str | None = None) -> dict[str, Any]:
    """Spawn a real isolated MCP stdio subprocess and verify initialize, tools, and handoff round-trip."""
    with tempfile.TemporaryDirectory(prefix="chronohmg_probe_") as tmpdir:
        tmp_db = str(Path(tmpdir) / "probe.db")
        cmd = [
            executable or sys.executable,
            "-m",
            "chronohmg.daemon.cli",
            "mcp",
            "--standalone",
            "--db",
            tmp_db,
            "--scope",
            "repo:smoketest",
        ]
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        try:
            init_resp = _send_rpc(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "chronohmg-probe", "version": "1.0"},
                    },
                },
            )
            if "result" not in init_resp or "protocolVersion" not in init_resp["result"]:
                return {"ok": False, "error": f"invalid initialize response: {init_resp}"}

            tools_resp = _send_rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            tool_names = [t.get("name") for t in tools_resp.get("result", {}).get("tools", []) if isinstance(t, dict)]
            has_handoff = "memory_handoff_save" in tool_names and "memory_handoff_resume" in tool_names
            if not has_handoff:
                return {
                    "ok": False,
                    "tools_count": len(tool_names),
                    "handoff_tools_present": False,
                    "error": "missing memory_handoff_save/memory_handoff_resume tools",
                }

            save_resp = _send_rpc(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_handoff_save",
                        "arguments": {
                            "task": "Smoketest handoff",
                            "summary": "Verified isolated MCP stdio round-trip.",
                            "next_steps": ["Proceed with coding"],
                            "files_touched": ["probe.py"],
                            "scope": "repo:smoketest",
                            "agent_id": "probe",
                        },
                    },
                },
            )
            if save_resp.get("result", {}).get("isError"):
                return {"ok": False, "error": f"memory_handoff_save failed: {save_resp}"}

            resume_resp = _send_rpc(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_handoff_resume",
                        "arguments": {"scope": "repo:smoketest", "budget": 420, "next_agent": "verifier"},
                    },
                },
            )
            if resume_resp.get("result", {}).get("isError"):
                return {"ok": False, "error": f"memory_handoff_resume failed: {resume_resp}"}
            content_items = resume_resp.get("result", {}).get("content", [])
            combined = "\n".join(str(c.get("text", "")) for c in content_items if isinstance(c, dict))
            verified = "Smoketest handoff" in combined
            return {
                "ok": verified,
                "tools_count": len(tool_names),
                "handoff_tools_present": True,
                "roundtrip_verified": verified,
                "error": None if verified else "resumed handoff did not contain saved task",
            }
        except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=min(timeout, 3.0))
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()


def connect_clients(
    *,
    daemon_url: str,
    db_path: str,
    targets: list[str] | tuple[str, ...] | None = None,
    repo_dir: str | Path | None = None,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    executable: str | None = None,
    dry_run: bool = False,
    install_hooks: bool = True,
    install_git_hook: bool = False,
    probe_mcp: bool = True,
) -> dict[str, Any]:
    """Safely merge ChronoHMG MCP entries, hooks, repo mirror files, and optional git hook.

    Existing unrelated JSON/TOML keys are always preserved, ``.chronohmg.bak`` backups
    are written prior to mutation, and corrupt JSON files are never overwritten.
    """
    selected = list(targets) if targets else list(AGENT_TARGETS)
    unknown = [t for t in selected if t not in AGENT_TARGETS]
    if unknown:
        raise ValueError(f"Unknown client target(s): {', '.join(unknown)}. Valid: {', '.join(AGENT_TARGETS)}")

    paths = agent_config_paths(home=home, platform_name=platform_name, appdata=appdata)
    results: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for target in selected:
        cmd = resolve_mcp_command(
            daemon_url,
            db_path,
            agent_id=_TARGET_AGENT_IDS[target],
            executable=executable,
            use_python_module=True,
        )
        entry: dict[str, Any]
        if target in ("claude_code", "claude_desktop", "cursor", "antigravity"):
            entry = {"command": cmd[0], "args": cmd[1:]}
            res = _merge_json_mcp_file(paths[target], section_key="mcpServers", entry_value=entry, dry_run=dry_run)
        elif target == "opencode":
            entry = {"type": "local", "command": cmd, "enabled": True}
            res = _merge_json_mcp_file(paths[target], section_key="mcp", entry_value=entry, dry_run=dry_run)
        else:
            res = _merge_codex_file(paths["codex"], block=build_codex_toml_block(cmd), dry_run=dry_run)
        results[target] = res
        if str(res.get("status", "")).startswith("error_"):
            errors.append(f"{target}: {res.get('error')}")

    hooks_result: dict[str, Any] | None = None
    if install_hooks and "claude_code" in selected:
        hooks_result = _merge_claude_hooks(
            paths["claude_code_settings"],
            daemon_url=daemon_url,
            db_path=db_path,
            executable=executable,
            platform_name=platform_name,
            dry_run=dry_run,
        )
        if str(hooks_result.get("status", "")).startswith("error_"):
            errors.append(f"claude_code_hooks: {hooks_result.get('error')}")

    repo_sync_result: dict[str, Any] | None = None
    git_hook_result: dict[str, Any] | None = None
    if repo_dir is not None:
        from .sync import install_git_post_commit_hook, sync_repo_files

        repo_path = Path(repo_dir).resolve()
        db_file = Path(db_path).expanduser() if db_path != ":memory:" else None
        open_path = str(db_file) if (db_file is not None and db_file.exists()) else ":memory:"
        with MemoryOS(db_path=open_path, config=ChronoConfig()) as mem:
            tracker = None
            if open_path != ":memory:":
                try:
                    from .tracker import AgentActivityTracker, derive_checkpoint_path

                    cp_path = derive_checkpoint_path(open_path)
                    tracker = AgentActivityTracker(checkpoint_path=cp_path)
                except (ImportError, TypeError):
                    tracker = None
            repo_sync_result = sync_repo_files(
                mem,
                tracker=tracker,
                repo_dir=repo_path,
                targets=("AGENTS.md", "CLAUDE.md", "cursor_rule"),
                dry_run=dry_run,
            )
        if install_git_hook:
            git_hook_result = install_git_post_commit_hook(
                repo_path,
                daemon_url=daemon_url,
                db_path=db_path,
                executable=executable,
                dry_run=dry_run,
            )

    probe_result: dict[str, Any] | None = None
    if probe_mcp and not dry_run:
        probe_result = run_mcp_stdio_smoketest(executable=executable)
        if not probe_result.get("ok"):
            errors.append(f"mcp_probe: {probe_result.get('error')}")

    return {
        "ok": len(errors) == 0,
        "dry_run": dry_run,
        "daemon_url": daemon_url,
        "db_path": db_path,
        "command_executable": executable or sys.executable,
        "clients": results,
        "claude_code_hooks": hooks_result,
        "repo_sync": repo_sync_result,
        "git_hook": git_hook_result,
        "mcp_probe": probe_result,
        "errors": errors,
    }


_CLIENT_LABELS: dict[str, str] = {
    "claude_code": "Claude Code",
    "claude_desktop": "Claude Desktop",
    "cursor": "Cursor",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
    "codex": "Codex",
}


def get_client_statuses(
    *,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
) -> list[dict[str, Any]]:
    """Return read-only connection status across all 6 supported coding agents."""
    paths = agent_config_paths(home=home, platform_name=platform_name, appdata=appdata)
    out: list[dict[str, Any]] = []
    for target in AGENT_TARGETS:
        p = paths[target]
        connected = False
        corrupt = False
        exists = p.exists()
        if exists:
            try:
                raw = p.read_text(encoding="utf-8")
                if target == "codex":
                    connected = CODEX_BLOCK_START in raw and CODEX_BLOCK_END in raw
                else:
                    data = json.loads(raw) if raw.strip() else {}
                    if not isinstance(data, dict):
                        corrupt = True
                    elif target == "opencode":
                        sec = data.get("mcp")
                        connected = isinstance(sec, dict) and isinstance(sec.get("chronohmg"), dict)
                    else:
                        sec = data.get("mcpServers")
                        connected = isinstance(sec, dict) and isinstance(sec.get("chronohmg"), dict)
            except (OSError, json.JSONDecodeError):
                corrupt = True
        out.append(
            {
                "target": target,
                "agent_id": _TARGET_AGENT_IDS[target],
                "label": _CLIENT_LABELS[target],
                "connected": connected,
                "exists": exists,
                "corrupt": corrupt,
                "path": str(p),
            }
        )
    return out


def _remove_codex_block(existing: str) -> tuple[str, bool]:
    start_idx = existing.find(CODEX_BLOCK_START)
    end_idx = existing.find(CODEX_BLOCK_END)
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        return existing, False
    after = end_idx + len(CODEX_BLOCK_END)
    cleaned = (existing[:start_idx].rstrip() + "\n\n" + existing[after:].lstrip()).strip()
    return (cleaned + "\n" if cleaned else ""), True


def disconnect_clients(
    *,
    targets: list[str] | tuple[str, ...] | None = None,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely remove ONLY ChronoHMG's MCP entry (and Claude hooks) after writing a ``.chronohmg.bak`` backup.

    Unrelated MCP servers and user settings are preserved untouched; corrupt JSON files
    are never overwritten.
    """
    selected = list(targets) if targets else list(AGENT_TARGETS)
    unknown = [t for t in selected if t not in AGENT_TARGETS]
    if unknown:
        raise ValueError(f"Unknown client target(s): {', '.join(unknown)}. Valid: {', '.join(AGENT_TARGETS)}")
    paths = agent_config_paths(home=home, platform_name=platform_name, appdata=appdata)
    results: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for target in selected:
        p = paths[target]
        if not p.exists():
            results[target] = {"status": "not_found", "path": str(p), "backup": None}
            continue
        if target == "codex":
            try:
                raw = p.read_text(encoding="utf-8")
                updated, changed = _remove_codex_block(raw)
                if not changed:
                    results[target] = {"status": "not_connected", "path": str(p), "backup": None}
                    continue
                bak: str | None = None
                if not dry_run:
                    bak = str(_backup_file(p))
                    _atomic_write_text(p, updated)
                results[target] = {"status": "would_disconnect" if dry_run else "disconnected", "path": str(p), "backup": bak}
            except OSError as exc:
                results[target] = {"status": "error_io", "path": str(p), "error": str(exc)}
                errors.append(f"{target}: {exc}")
            continue

        sec_key = "mcp" if target == "opencode" else "mcpServers"
        try:
            raw = p.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("JSON root must be an object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            results[target] = {"status": "error_corrupt_json", "path": str(p), "error": str(exc)}
            errors.append(f"{target}: {exc}")
            continue
        section = data.get(sec_key)
        if not isinstance(section, dict) or "chronohmg" not in section:
            results[target] = {"status": "not_connected", "path": str(p), "backup": None}
            continue
        bak = None
        if not dry_run:
            bak = str(_backup_file(p))
            del section["chronohmg"]
            _atomic_write_text(p, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        results[target] = {"status": "would_disconnect" if dry_run else "disconnected", "path": str(p), "backup": bak}

    hooks_result: dict[str, Any] | None = None
    if "claude_code" in selected:
        hooks_path = paths["claude_code_settings"]
        hooks_result = _remove_claude_hooks(hooks_path, dry_run=dry_run)
        if str(hooks_result.get("status", "")).startswith("error_"):
            errors.append(f"claude_code_hooks: {hooks_result.get('error')}")

    return {
        "ok": len(errors) == 0,
        "dry_run": dry_run,
        "clients": results,
        "claude_code_hooks": hooks_result,
        "errors": errors,
    }


def _remove_claude_hooks(path: Path, *, dry_run: bool) -> dict[str, Any]:
    """Safely remove ONLY ChronoHMG hook groups from Claude Code ``settings.json``."""
    if not path.exists():
        return {"status": "not_found", "path": str(path), "backup": None}
    existing, _existed, err = _load_json_object(path)
    if err is not None or existing is None:
        return {"status": "error_corrupt_json", "path": str(path), "error": err or "corrupt JSON"}
    hooks = existing.get("hooks")
    if not isinstance(hooks, dict):
        return {"status": "not_connected", "path": str(path), "backup": None}
    updated_hooks = dict(hooks)
    changed = False
    for event_name, hook_cli_name in (
        ("SessionStart", "session-start"),
        ("UserPromptSubmit", "user-prompt-submit"),
        ("PreCompact", "pre-compact"),
        ("Stop", "stop"),
        ("StopFailure", "stop-failure"),
    ):
        raw_list = updated_hooks.get(event_name)
        if not isinstance(raw_list, list):
            continue
        preserved = [g for g in raw_list if not _is_chronohmg_hook_group(g, hook_cli_name)]
        if len(preserved) != len(raw_list):
            if preserved:
                updated_hooks[event_name] = preserved
            else:
                updated_hooks.pop(event_name, None)
            changed = True
    if not changed:
        return {"status": "not_connected", "path": str(path), "backup": None}
    updated = dict(existing)
    if updated_hooks:
        updated["hooks"] = updated_hooks
    else:
        updated.pop("hooks", None)
    bak: str | None = None
    if not dry_run:
        bak = str(_backup_file(path))
        _atomic_write_text(path, json.dumps(updated, indent=2, ensure_ascii=False) + "\n")
    return {"status": "would_disconnect" if dry_run else "disconnected", "path": str(path), "backup": bak}
