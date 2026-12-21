"""Cross-platform user-level auto-start service manager for ``chronohmgd``.

Generates and manages user-scoped background launchers with zero administrator
privileges:
- Windows: Startup folder VBScript (``chronohmgd-start.vbs``) launching hidden
- macOS: LaunchAgent plist (``~/Library/LaunchAgents/dev.chronohmg.daemon.plist``)
- Linux: systemd user unit (``~/.config/systemd/user/chronohmgd.service``)
"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import sys
from typing import Any
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape

from .config import default_home_dir

WINDOWS_SERVICE_FILE = "chronohmgd-start.vbs"
MACOS_SERVICE_LABEL = "dev.chronohmg.daemon"
MACOS_SERVICE_FILE = f"{MACOS_SERVICE_LABEL}.plist"
LINUX_SERVICE_FILE = "chronohmgd.service"


def _normalize_platform(platform_name: str | None = None) -> str:
    raw = (platform_name if platform_name is not None else sys.platform).lower()
    if raw.startswith("win") or raw == "nt":
        return "windows"
    if raw == "darwin" or raw.startswith("mac"):
        return "macos"
    return "linux"


def _resolve_port_and_host(daemon_url: str, host: str, port: int) -> tuple[str, int]:
    parsed = urlparse(daemon_url)
    resolved_host = parsed.hostname or host
    resolved_port = parsed.port if parsed.port is not None else port
    return resolved_host, int(resolved_port)


def _windows_python_executable(executable: str | None = None) -> str:
    exe = Path(executable or sys.executable)
    if exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def _vbscript_quote(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _systemd_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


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


def service_file_path(
    *,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
) -> Path:
    """Return the user-level auto-start service file path for the target OS."""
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
        return roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / WINDOWS_SERVICE_FILE

    if plat == "macos":
        return base / "Library" / "LaunchAgents" / MACOS_SERVICE_FILE

    return base / ".config" / "systemd" / "user" / LINUX_SERVICE_FILE


def render_service_content(
    *,
    daemon_url: str = "http://127.0.0.1:7437",
    db_path: str | None = None,
    host: str = "127.0.0.1",
    port: int = 7437,
    platform_name: str | None = None,
    executable: str | None = None,
    home: str | Path | None = None,
) -> str:
    """Render the OS-native auto-start launcher contents for ``chronohmgd serve``."""
    plat = _normalize_platform(platform_name)
    resolved_host, resolved_port = _resolve_port_and_host(daemon_url, host, port)
    resolved_db = db_path or str(
        (Path(home).expanduser() / ".chronohmg" / "brain.db")
        if home is not None
        else (default_home_dir() / "brain.db")
    )

    if plat == "windows":
        exe = _windows_python_executable(executable)
        args = [exe, "-m", "chronohmg.daemon.cli", "serve", "--host", resolved_host, "--port", str(resolved_port), "--db", resolved_db]
        cmd_line = " ".join(f'"{a}"' if (" " in a or "\t" in a) else a for a in args)
        return "\n".join(
            [
                "' ChronoHMG user-level auto-start launcher (hidden window, zero admin rights)",
                "Option Explicit",
                "Dim objShell, strCmd",
                'Set objShell = CreateObject("WScript.Shell")',
                f"strCmd = {_vbscript_quote(cmd_line)}",
                "objShell.Run strCmd, 0, False",
                "",
            ]
        )

    exe = str(executable or sys.executable)
    cmd_args = [exe, "-m", "chronohmg.daemon.cli", "serve", "--host", resolved_host, "--port", str(resolved_port), "--db", resolved_db]

    if plat == "macos":
        state_dir = (Path(home).expanduser() / ".chronohmg") if home is not None else default_home_dir()
        stdout_log = str(state_dir / "daemon.log")
        stderr_log = str(state_dir / "daemon.err.log")
        arg_lines = "\n".join(f"        <string>{xml_escape(a)}</string>" for a in cmd_args)
        return "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
                '<plist version="1.0">',
                "<dict>",
                "    <key>Label</key>",
                f"    <string>{xml_escape(MACOS_SERVICE_LABEL)}</string>",
                "    <key>ProgramArguments</key>",
                "    <array>",
                arg_lines,
                "    </array>",
                "    <key>RunAtLoad</key>",
                "    <true/>",
                "    <key>KeepAlive</key>",
                "    <true/>",
                "    <key>StandardOutPath</key>",
                f"    <string>{xml_escape(stdout_log)}</string>",
                "    <key>StandardErrorPath</key>",
                f"    <string>{xml_escape(stderr_log)}</string>",
                "</dict>",
                "</plist>",
                "",
            ]
        )

    exec_start = " ".join(_systemd_quote(a) if any(ch in a for ch in ' \t"\\%') else a for a in cmd_args)
    return "\n".join(
        [
            "[Unit]",
            "Description=ChronoHMG Local Memory Kernel Daemon",
            "After=network.target",
            "",
            "[Service]",
            "Type=simple",
            f"ExecStart={exec_start}",
            "Restart=on-failure",
            "RestartSec=2",
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def _activation_hint(plat: str, target: Path) -> str:
    if plat == "windows":
        return f"Runs automatically at sign-in via Startup folder ({target.name}); launch now with wscript {shlex.quote(str(target))}."
    if plat == "macos":
        return f"Activate now with: launchctl load {shlex.quote(str(target))}"
    return "Activate now with: systemctl --user daemon-reload && systemctl --user enable --now chronohmgd.service"


def install_service(
    *,
    daemon_url: str = "http://127.0.0.1:7437",
    db_path: str | None = None,
    host: str = "127.0.0.1",
    port: int = 7437,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    executable: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install the OS-appropriate user-level auto-start service definition for ``chronohmgd``."""
    plat = _normalize_platform(platform_name)
    target = service_file_path(home=home, platform_name=plat, appdata=appdata)
    content = render_service_content(
        daemon_url=daemon_url,
        db_path=db_path,
        host=host,
        port=port,
        platform_name=plat,
        executable=executable,
        home=home,
    )
    if dry_run:
        return {
            "ok": True,
            "platform": plat,
            "status": "dry_run",
            "path": str(target),
            "content": content,
            "hint": _activation_hint(plat, target),
        }

    _atomic_write_text(target, content)
    return {
        "ok": True,
        "platform": plat,
        "status": "installed",
        "path": str(target),
        "content": content,
        "hint": _activation_hint(plat, target),
    }


def service_status(
    *,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    daemon_url: str = "http://127.0.0.1:7437",
) -> dict[str, Any]:
    """Report whether the user-level auto-start file is installed and whether the daemon answers."""
    from .mcp_server import daemon_is_alive

    plat = _normalize_platform(platform_name)
    target = service_file_path(home=home, platform_name=plat, appdata=appdata)
    installed = target.exists()
    content_preview: str | None = None
    if installed:
        try:
            content_preview = target.read_text(encoding="utf-8", errors="replace")[:400]
        except OSError:
            content_preview = None
    return {
        "ok": True,
        "platform": plat,
        "installed": installed,
        "path": str(target),
        "daemon_url": daemon_url,
        "daemon_alive": daemon_is_alive(daemon_url, timeout=0.8),
        "content_preview": content_preview,
    }


def uninstall_service(
    *,
    home: str | Path | None = None,
    platform_name: str | None = None,
    appdata: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove the user-level auto-start service file if present."""
    plat = _normalize_platform(platform_name)
    target = service_file_path(home=home, platform_name=plat, appdata=appdata)
    if not target.exists():
        return {
            "ok": True,
            "platform": plat,
            "status": "not_installed",
            "path": str(target),
        }
    if dry_run:
        return {
            "ok": True,
            "platform": plat,
            "status": "dry_run_remove",
            "path": str(target),
        }
    target.unlink()
    return {
        "ok": True,
        "platform": plat,
        "status": "removed",
        "path": str(target),
    }
