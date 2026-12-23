"""Live ASCII/ANSI ``htop``-style terminal dashboard for ``chronohmgd top`` (zero external deps)."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from .. import __version__
from ..mos import MemoryOS


def _bar(ratio: float, width: int = 24) -> str:
    """Render an ASCII percentage meter safe on Windows cp1252 and POSIX terminals."""
    r = max(0.0, min(1.0, ratio))
    filled = int(round(r * width))
    return "[" + ("#" * filled) + ("." * (width - filled)) + "]"


_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def _sanitize_text(text: str) -> str:
    """Strip ANSI escape sequences and collapse control characters for safe box rendering."""
    cleaned = _ANSI_RE.sub("", text)
    return _CTRL_RE.sub(" ", cleaned)


def _safe_stdout_write(text: str) -> None:
    """Write text without crashing Windows cp1252 consoles on non-ASCII event summaries."""
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        sys.stdout.write(text)
    except UnicodeEncodeError:
        safe = text.encode(enc, errors="replace").decode(enc, errors="replace")
        sys.stdout.write(safe)
    sys.stdout.flush()


def _clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(0, width - 3)] + "..."


def render_dashboard(stats: dict[str, Any], *, width: int = 78, source_label: str = "live") -> str:
    """Render one complete frame of the ChronoHMG Memory Kernel dashboard."""
    w = max(62, width)
    inner = w - 4
    bar_top = "+" + "-" * (w - 2) + "+"
    bar_mid = "+" + "-" * (w - 2) + "+"

    def row(text: str) -> str:
        """Format one fixed-width bordered dashboard line."""
        return f"| {_clip(_sanitize_text(text), inner).ljust(inner)} |"

    l0_states = stats.get("l0_by_state", {})
    hot_l0 = int(stats.get("hot_l0_total", 0))
    cold = int(stats.get("cold_archived", 0))
    total_mem = max(1, hot_l0 + cold)
    hot_ratio = hot_l0 / total_mem

    cne = float(stats.get("cne_bypass_rate", 0.0))
    fill = float(stats.get("avg_budget_fill", 0.0))
    pref = float(stats.get("prefetch_hit_rate", 0.0))

    dmeta = stats.get("daemon") or {}
    ver = dmeta.get("version", __version__)
    clock = float(stats.get("logical_clock", 0.0))
    uptime = dmeta.get("uptime_sec")
    up_str = f"up {uptime:.0f}s" if isinstance(uptime, (int, float)) else "embedded"
    reqs = dmeta.get("http_requests", 0)
    db_path = str(dmeta.get("db_path", source_label))

    lines = [
        bar_top,
        row(f"CHRONOHMG KERNEL MONITOR (v{ver})   [{source_label}]   {up_str}   tau={clock:.1f}"),
        row(f"DB: {db_path}   HTTP reqs: {reqs}   Embedder: {stats.get('embed_model_id', '?')}"),
        bar_mid,
        row(f"Hot RAM L=0 : {_bar(hot_ratio, 22)}  {hot_l0:5d} hot / {cold:5d} cold ({hot_ratio * 100:5.1f}%)"),
        row(f"CNE Bypass  : {_bar(cne, 22)}  {cne * 100:5.1f}% queries skipped (0 tok)"),
        row(f"Budget Fill : {_bar(fill, 22)}  {fill * 100:5.1f}% avg B utilization"),
        row(f"Prefetch Hit: {_bar(pref, 22)}  {pref * 100:5.1f}% W_spec ({stats.get('spec_working_set', 0)} staged)"),
        bar_mid,
        row(
            f"States (L=0): active={l0_states.get('active', 0)}  "
            f"validated={l0_states.get('validated', 0)}  "
            f"stale={l0_states.get('stale', 0)}  "
            f"archived={l0_states.get('archived', 0)}"
        ),
        row(
            f"Graph Totals: hubs(L1/L2)={stats.get('hubs_l1_l2', 0)}  "
            f"edges={stats.get('edges', 0)}  "
            f"evlog={stats.get('evidence_log_rows', 0)}"
        ),
        bar_mid,
        row("SCOPED FORK NAMESPACES (active | validated | stale)"),
    ]

    scopes: dict[str, dict[str, int]] = stats.get("scopes") or {}
    if not scopes:
        lines.append(row("  (no scoped L=0 memories yet)"))
    else:
        for sc in sorted(scopes.keys())[:6]:
            s = scopes[sc]
            lines.append(
                row(f"  {sc:<24s}  act={s.get('active', 0):<4d} val={s.get('validated', 0):<4d} stale={s.get('stale', 0):<4d}")
            )

    lines.append(bar_mid)
    lines.append(row("RECENT KERNEL EVENTS (tau | kind | scope | summary)"))
    events: list[dict[str, Any]] = stats.get("recent_events") or []
    if not events:
        lines.append(row("  (no events recorded yet)"))
    else:
        for ev in events[-8:]:
            lines.append(
                row(
                    f"  {float(ev.get('tau', 0)):6.1f} | {str(ev.get('kind', '')):<10s} | "
                    f"{str(ev.get('scope', '')):<12s} | {ev.get('summary', '')}"
                )
            )
    lines.append(bar_top)
    return "\n".join(lines)


def _fetch_http_stats(url: str, auth_token: str | None = None) -> dict[str, Any]:
    headers = {}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    req = urllib.request.Request(f"{url.rstrip('/')}/v1/stats", headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        parsed = json.loads(resp.read().decode("utf-8"))
        if not isinstance(parsed, dict):
            return {}
        return parsed


def run_dashboard(
    *,
    daemon_url: str | None = None,
    db_path: str | None = None,
    auth_token: str | None = None,
    interval: float = 1.0,
    once: bool = False,
) -> int:
    """Run the live refreshing terminal dashboard (or print one frame with ``once=True``)."""
    mem: MemoryOS | None = None
    try:
        while True:
            try:
                if daemon_url:
                    stats = _fetch_http_stats(daemon_url, auth_token=auth_token)
                    label = daemon_url
                else:
                    if mem is None:
                        mem = MemoryOS(db_path=db_path or ":memory:")
                    stats = mem.stats()
                    stats["daemon"] = {"db_path": mem.store.db_path}
                    stats["recent_events"] = mem.store.recent_events(limit=12)
                    label = "offline-db"
            except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
                print(f"Cannot reach daemon at {daemon_url}: {exc}", file=sys.stderr)
                return 2

            frame = render_dashboard(stats, source_label=label)
            if once:
                _safe_stdout_write(frame + "\n")
                return 0
            _safe_stdout_write("\x1b[2J\x1b[H" + frame + "\nPress Ctrl+C to exit.\n")
            time.sleep(max(0.2, interval))
    except KeyboardInterrupt:
        return 0
    finally:
        if mem is not None:
            mem.close()
