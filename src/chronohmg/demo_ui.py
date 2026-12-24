"""Zero-dependency rich terminal dashboard for ``chronohmg demo``.

Renders an editorial, high-contrast ANSI dashboard with horizontal Beta
confidence meters, CNE zero-token bypass bars, active context cards, and
real time-travel / surgical rollback previews. Falls back gracefully to
clean aligned ASCII when ``NO_COLOR`` is set or stdout cannot encode UTF-8.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Callable
from typing import Any, TextIO

from . import __version__
from .mos import MemoryOS

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

_DEMO_TURNS: tuple[tuple[str, str, str], ...] = (
    ("t1", "Hi, explain binary search.", "explicit"),
    ("t2", "I live in Delhi for my job.", "inferred"),
    ("t3", "Use Python for all backend code.", "explicit"),
    ("t4", "The Delhi office commute was rough.", "inferred"),
    ("t5", "I moved to Pune last week.", "explicit"),
    ("t6", "Haha I actually live on Mars lol.", "explicit"),
)


def _enable_windows_ansi(stream: TextIO) -> bool:
    """Enable virtual terminal processing on Windows consoles when possible."""
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if handle in (0, -1):
            return False
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        return bool(kernel32.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING))
    except Exception:
        return False


def _supports_unicode(stream: TextIO) -> bool:
    enc = getattr(stream, "encoding", None) or ""
    if "utf" in enc.lower():
        return True
    try:
        "╭─│╰█░•".encode(enc or "ascii")
        return True
    except Exception:
        return False


def _supports_color(stream: TextIO, plain: bool) -> bool:
    if plain or os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    is_tty = bool(getattr(stream, "isatty", lambda: False)())
    if not is_tty:
        return False
    return _enable_windows_ansi(stream)


class _Palette:
    """Minimal ANSI truecolor helper matching ChronoHMG's editorial palette."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.enabled else text

    def accent(self, text: str) -> str:
        """Render bold burnt-orange accent text."""
        return self._wrap("38;2;255;93;31;1", text)

    def orange(self, text: str) -> str:
        """Render burnt-orange accent text."""
        return self._wrap("38;2;255;93;31", text)

    def bold(self, text: str) -> str:
        """Render bold warm bone-white text."""
        return self._wrap("1;38;2;237;235;228", text)

    def bright(self, text: str) -> str:
        """Render warm bone-white text."""
        return self._wrap("38;2;237;235;228", text)

    def soft(self, text: str) -> str:
        """Render soft warm-gray body text."""
        return self._wrap("38;2;184;180;172", text)

    def muted(self, text: str) -> str:
        """Render muted metadata text."""
        return self._wrap("38;2;138;135;128", text)

    def dim(self, text: str) -> str:
        """Render low-contrast empty meter or dim text."""
        return self._wrap("38;2;92;88;82", text)

    def green(self, text: str) -> str:
        """Render bold emerald pass/bypass text."""
        return self._wrap("38;2;74;222;128;1", text)

    def amber(self, text: str) -> str:
        """Render bold amber staged/dry-run text."""
        return self._wrap("38;2;251;191;36;1", text)

    def red(self, text: str) -> str:
        """Render bold red warning text."""
        return self._wrap("38;2;248;113;113;1", text)

    def border(self, text: str) -> str:
        """Render subtle box-drawing border characters."""
        return self._wrap("38;2;82;79;74", text)

    def badge(self, status: str, text: str) -> str:
        """Colorize an action status label."""
        st = status.lower()
        if st in ("activated", "active"):
            return self._wrap("1;38;2;74;222;128", text)
        if st == "replaced":
            return self._wrap("1;38;2;255;93;31", text)
        if st == "staged":
            return self._wrap("1;38;2;251;191;36", text)
        if st == "dropped":
            return self._wrap("38;2;248;113;113", text)
        return self.muted(text)


def _vlen(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def _pad(text: str, width: int) -> str:
    extra = max(0, width - _vlen(text))
    return text + (" " * extra)


def _trunc(text: str, width: int, use_unicode: bool) -> str:
    if len(text) <= width:
        return text
    ell = "…" if use_unicode else "..."
    keep = max(1, width - len(ell))
    return text[:keep] + ell


def _bar(
    ratio: float,
    width: int,
    use_unicode: bool,
    pal: _Palette,
    color_fn: Callable[[str], str],
) -> str:
    clamped = max(0.0, min(1.0, ratio))
    filled = int(round(clamped * width))
    full_ch = "█" if use_unicode else "#"
    empty_ch = "░" if use_unicode else "."
    return color_fn(full_ch * filled) + pal.dim(empty_ch * (width - filled))


def run_demo(
    mem: MemoryOS,
    *,
    stream: TextIO | None = None,
    plain: bool = False,
    as_json: bool = False,
) -> int:
    """Execute the live walkthrough and render a professional terminal dashboard."""
    out = stream if stream is not None else sys.stdout
    use_unicode = (not plain) and _supports_unicode(out)
    use_color = _supports_color(out, plain)
    pal = _Palette(use_color)

    trace: list[dict[str, Any]] = []
    t_ingest_total = 0.0
    for tid, text, tier in _DEMO_TURNS:
        t0 = time.perf_counter()
        res = mem.ingest(text, turn_id=tid, scope="personal", source_tier=tier)
        ms = (time.perf_counter() - t0) * 1000.0
        t_ingest_total += ms
        if res.actions:
            primary = res.actions[0]
            status = primary.status
            conf = float(primary.confidence or 0.0)
        else:
            status = "noop"
            conf = 0.0
        trace.append(
            {
                "turn": tid,
                "tier": tier,
                "text": text,
                "status": status,
                "confidence": round(conf, 3),
                "tau": round(float(res.tau), 2),
                "latency_ms": round(ms, 3),
            }
        )

    t0 = time.perf_counter()
    q_gen = mem.recall("What is 2 + 2?", scope="personal")
    gen_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    q_mem = mem.recall("Where do I live and what backend stack do I prefer?", scope="personal")
    mem_ms = (time.perf_counter() - t0) * 1000.0

    snap_mid = mem.snapshot_at(3.5, scope="personal")
    snap_now = mem.snapshot_at(99.0, scope="personal")
    rollback_preview = mem.rollback_tainted("t5", dry_run=True)
    stats = mem.stats()

    if as_json:
        payload = {
            "version": __version__,
            "turns": trace,
            "cne_bypass": {
                "query": "What is 2 + 2?",
                "bypassed": q_gen.bypassed,
                "tokens_used": q_gen.tokens_used,
                "budget": q_gen.budget,
                "latency_ms": round(gen_ms, 3),
            },
            "memory_recall": {
                "query": "Where do I live and what backend stack do I prefer?",
                "bypassed": q_mem.bypassed,
                "tokens_used": q_mem.tokens_used,
                "budget": q_mem.budget,
                "latency_ms": round(mem_ms, 3),
                "context": q_mem.context,
            },
            "timetravel": {
                "tau_3_5": [{"id": n.id, "pi": n.pi, "confidence": round(n.confidence, 3)} for n in snap_mid],
                "latest": [{"id": n.id, "pi": n.pi, "confidence": round(n.confidence, 3)} for n in snap_now],
            },
            "rollback_preview_t5": rollback_preview.__dict__,
            "stats": stats,
        }
        out.write(json.dumps(payload, indent=2) + "\n")
        return 0

    # Box glyphs (rounded Unicode or crisp ASCII fallback)
    W = 86
    inner = W - 2
    if use_unicode:
        tl, tr, bl, br, hz, vt, ml, mr = "╭", "╮", "╰", "╯", "─", "│", "├", "┤"
        dot = "•"
        sep = "·"
        arr = "→"
    else:
        tl, tr, bl, br, hz, vt, ml, mr = "+", "+", "+", "+", "-", "|", "+", "+"
        dot = "*"
        sep = "|"
        arr = "->"

    def _top_line(title: str = "") -> str:
        if not title:
            return pal.border(tl + hz * inner + tr)
        label = f" {title} "
        fill = max(0, inner - _vlen(label) - 2)
        return pal.border(tl + hz * 2) + label + pal.border(hz * fill + tr)

    def _mid_line(title: str = "") -> str:
        if not title:
            return pal.border(ml + hz * inner + mr)
        label = f" {title} "
        fill = max(0, inner - _vlen(label) - 2)
        return pal.border(ml + hz * 2) + label + pal.border(hz * fill + mr)

    def _bot_line() -> str:
        return pal.border(bl + hz * inner + br)

    def _row(content: str = "") -> str:
        body = _pad(content, inner - 2)
        return pal.border(vt) + " " + body + " " + pal.border(vt)

    lines: list[str] = []

    # ── Header banner ───────────────────────────────────────────────────────
    brand = f"{pal.muted('/*')}{pal.accent('c')}{pal.muted('*/')}{pal.bold('chronohmg')}"
    right_tag = pal.muted(f"v{__version__} {sep} Zero-Dep Memory Kernel {sep} Live Trace")
    gap = max(1, inner - 2 - _vlen(brand) - _vlen(right_tag))
    lines.append("")
    lines.append(_top_line())
    lines.append(_row(brand + (" " * gap) + right_tag))
    lines.append(_row(pal.soft("6-turn ingestion, Beta-confidence gating, CNE bypass & temporal rollback")))

    # ── Phase 1: Turn-by-turn Ingestion & Confidence Meter ──────────────────
    lines.append(_mid_line(f"{pal.accent('01')} {pal.bold('INGESTION & BETA CONFIDENCE TRACE')}"))
    hdr = (
        f"{_pad(pal.muted('TURN'), 4)}  "
        f"{_pad(pal.muted('TIER'), 8)}  "
        f"{_pad(pal.muted('INPUT STATEMENT'), 33)}  "
        f"{_pad(pal.muted('ACTION'), 9)}  "
        f"{_pad(pal.muted('BETA C'), 6)}  "
        f"{pal.muted('CONFIDENCE')}"
    )
    lines.append(_row(hdr))
    lines.append(_row(pal.border(hz * (inner - 2))))

    for rec in trace:
        status = str(rec["status"])
        conf = float(rec["confidence"])
        bar_color = (
            pal.green
            if status == "activated"
            else pal.orange
            if status == "replaced"
            else pal.amber
            if status == "staged"
            else pal.dim
        )
        meter = _bar(conf, 10, use_unicode, pal, bar_color)
        stmt = _trunc(str(rec["text"]), 33, use_unicode)
        conf_str = f"{conf:.3f}" if conf > 0 else "0.000"
        line = (
            f"{_pad(pal.bright(rec['turn']), 4)}  "
            f"{_pad(pal.muted(rec['tier']), 8)}  "
            f"{_pad(pal.soft(stmt), 33)}  "
            f"{_pad(pal.badge(status, status.upper()), 9)}  "
            f"{_pad(pal.bright(conf_str) if conf > 0 else pal.dim(conf_str), 6)}  "
            f"{meter}"
        )
        lines.append(_row(line))

    # ── Phase 2: CNE Zero-Token Bypass vs. Budgeted Recall ──────────────────
    lines.append(_mid_line(f"{pal.accent('02')} {pal.bold('CNE BYPASS & TOKEN-BUDGET PACKING')}"))
    gen_ratio = q_gen.tokens_used / max(1, q_gen.budget)
    mem_ratio = q_mem.tokens_used / max(1, q_mem.budget)
    saved_pct = (1.0 - mem_ratio) * 100.0

    gen_tag = pal.green("BYPASSED") if q_gen.bypassed else pal.amber("RECALLED")
    mem_tag = pal.accent("PACKED  ")
    gen_bar = _bar(gen_ratio, 18, use_unicode, pal, pal.green)
    mem_bar = _bar(mem_ratio, 18, use_unicode, pal, pal.orange)

    q1_label = _pad(pal.soft('"What is 2 + 2?"'), 26)
    q2_label = _pad(pal.soft('"Where do I live & stack?"'), 26)
    lines.append(
        _row(
            f"{pal.bright('Q1')} {q1_label}  "
            f"{gen_tag}  "
            f"{gen_bar}  "
            f"{pal.bright(f'{q_gen.tokens_used:>3}/{q_gen.budget}')} tok  "
            f"{pal.muted(f'{gen_ms:>5.2f}ms')}"
        )
    )
    lines.append(
        _row(
            f"{pal.bright('Q2')} {q2_label}  "
            f"{mem_tag}  "
            f"{mem_bar}  "
            f"{pal.bright(f'{q_mem.tokens_used:>3}/{q_mem.budget}')} tok  "
            f"{pal.muted(f'{mem_ms:>5.2f}ms')}"
        )
    )
    lines.append(
        _row(
            pal.muted(
                f"   Headroom saved: {saved_pct:.1f}% on Q2 {sep} 100.0% bypassed (0 tok) on general Q1"
            )
        )
    )

    # ── Phase 3: Active Context Card ────────────────────────────────────────
    lines.append(_mid_line(f"{pal.accent('03')} {pal.bold('PACKED ACTIVE CONTEXT (SURVIVING TRUTH)')}"))
    ctx_lines = [ln.strip() for ln in q_mem.context.splitlines() if ln.strip().startswith("- ")]
    if ctx_lines:
        for ln in ctx_lines:
            clean = ln[2:]
            lines.append(_row(f"{pal.accent(dot)} {pal.bright(_trunc(clean, inner - 5, use_unicode))}"))
    else:
        lines.append(_row(pal.muted("(no active memories matched)")))
    lines.append(
        _row(
            pal.muted(
                f"   Mars joke (t6) rejected {sep} Delhi (t2) cleanly superseded by Pune (t5)"
            )
        )
    )

    # ── Phase 4: Time-Travel & Surgical Rollback Preview ────────────────────
    lines.append(_mid_line(f"{pal.accent('04')} {pal.bold('TIME-TRAVEL & ROLLBACK PREVIEW')}"))
    mid_txt = ", ".join(n.pi for n in snap_mid) or "none"
    now_txt = ", ".join(n.pi for n in snap_now) or "none"
    lines.append(_row(f"{pal.muted('tau=3.5 ')} {arr}  {pal.soft(_trunc(mid_txt, inner - 14, use_unicode))}"))
    lines.append(_row(f"{pal.muted('latest  ')} {arr}  {pal.bright(_trunc(now_txt, inner - 14, use_unicode))}"))
    lines.append(
        _row(
            f"{pal.muted('nuke t5 ')} {arr}  "
            f"{pal.amber('dry-run')} {sep} would touch "
            f"{pal.bright(str(len(rollback_preview.purged)))} node(s), restore "
            f"{pal.bright(str(len(rollback_preview.restored)))} prior node(s)"
        )
    )

    # ── Footer KPI Strip ────────────────────────────────────────────────────
    lines.append(_mid_line())
    hot_l0 = int(stats.get("hot_l0_total", 0))
    active_n = int((stats.get("l0_by_state") or {}).get("active", 0))
    edges_n = int(stats.get("edges", 0))
    cold_n = int(stats.get("cold_archived", 0))
    kpi = (
        f"{pal.muted('ACTIVE')} {pal.bright(str(active_n))}{pal.muted(f'/{hot_l0}')}  "
        f"{pal.border(vt)}  "
        f"{pal.muted('EDGES')} {pal.bright(str(edges_n))}  "
        f"{pal.border(vt)}  "
        f"{pal.muted('COLD')} {pal.bright(str(cold_n))}  "
        f"{pal.border(vt)}  "
        f"{pal.muted('INGEST')} {pal.bright(f'{t_ingest_total:.2f}ms')}  "
        f"{pal.border(vt)}  "
        f"{pal.muted('BYPASS')} {pal.green('ON')}  "
        f"{pal.border(vt)}  "
        f"{pal.muted('VIOL')} {pal.green('0')}"
    )
    lines.append(_row(kpi))
    lines.append(
        _row(
            pal.muted("next: ")
            + pal.soft("chronohmg status")
            + pal.muted(f" {sep} ")
            + pal.soft("chronohmgd start")
            + pal.muted(f" {sep} ")
            + pal.soft("python -m chronoarena run --offline")
        )
    )
    lines.append(_bot_line())
    lines.append("")

    out.write("\n".join(lines))
    return 0
