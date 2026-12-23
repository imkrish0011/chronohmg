"""ASCII/Markdown scoreboard, forensic Markdown report, and B&W chart rendering."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _ascii_safe(text: str) -> str:
    """Replace non-ASCII characters so output renders cleanly on Windows cp1252 consoles."""
    return text.encode("ascii", errors="replace").decode("ascii")


def _fmt_pct(value: float | None) -> str:
    """Format an optional percentage value."""
    return "N/A" if value is None else f"{value:.1f}%"


def _skipped_label(reason: str) -> str:
    """Format a concise transparent status string for skipped engines."""
    if "not installed" in reason.lower():
        return "SKIPPED (not installed)"
    return "SKIPPED"


def _render_md_table(headers: list[str], rows: list[list[str]]) -> str:
    """Render a clean pipe-delimited Markdown/ASCII table."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    header_line = "| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)) + " |"
    sep_line = "|-" + "-|-".join("-" * widths[i] for i in range(len(headers))) + "-|"
    body_lines = [
        "| " + " | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) + " |"
        for row in rows
    ]
    return "\n".join([header_line, sep_line, *body_lines])


def _breakdown_rows(results: dict[str, Any]) -> tuple[list[str], list[list[str]]]:
    """Build rows showing per-attack and per-category pass % across active engines."""
    engines_ok = [
        data for data in results.get("engines", {}).values() if data.get("status") == "OK"
    ]
    headers = ["Engine", "Overall"]
    attacks: list[str] = list(results.get("summary", {}).get("attacks", []))
    non_attack_sources: list[str] = [
        src
        for src in results.get("summary", {}).get("sources", [])
        if not src.lower().startswith("attack")
    ]
    columns: list[tuple[str, str, str]] = []  # (label, dict_key, bucket_key)
    for src in non_attack_sources:
        columns.append((src, "by_source", src))
    for atk in attacks:
        columns.append((f"atk:{atk}", "by_attack", atk))
    headers.extend(col[0] for col in columns)

    rows: list[list[str]] = []
    for data in engines_ok:
        row = [str(data["name"]), _fmt_pct(data.get("overall_pass_pct"))]
        for _label, dict_key, bucket_key in columns:
            bucket = data.get(dict_key, {}).get(bucket_key)
            row.append(_fmt_pct(bucket["pass_pct"]) if bucket else "N/A")
        rows.append(row)
    return headers, rows


def format_scoreboard(results: dict[str, Any]) -> str:
    """Render an ASCII/Markdown scoreboard safe for Windows ``cp1252`` consoles."""
    summary = results.get("summary", {})
    headers = [
        "Engine",
        "Status",
        "Pass %",
        "Passed",
        "Avg Tok",
        "CNE Byp %",
        "Mean ms",
        "P95 ms",
        "Budget Viol",
    ]
    rows: list[list[str]] = []
    skipped_notes: list[str] = []

    for name, data in results.get("engines", {}).items():
        status = data.get("status", "UNKNOWN")
        if status != "OK":
            reason = str(data.get("reason", "Unavailable"))
            label = _skipped_label(reason)
            rows.append([str(name), label, "-", "-", "-", "-", "-", "-", "-"])
            skipped_notes.append(f"- {name}: {reason}")
            continue
        rows.append(
            [
                str(name),
                "OK",
                _fmt_pct(data.get("overall_pass_pct")),
                f"{data.get('passed_queries', 0)}/{data.get('total_queries', 0)}",
                f"{float(data.get('avg_tokens', 0.0)):.1f}",
                _fmt_pct(data.get("cne_bypass_pct")),
                f"{float(data.get('mean_latency_ms', 0.0)):.2f}",
                f"{float(data.get('p95_latency_ms', 0.0)):.2f}",
                str(data.get("budget_violations", 0)),
            ]
        )

    parts = [
        (
            f"ChronoArena Scoreboard | Scenarios: {summary.get('scenario_count', 0)} | "
            f"Queries: {summary.get('query_count', 0)} | Judge: {results.get('judge_mode', 'heuristic')}"
        ),
        _render_md_table(headers, rows),
    ]

    if summary.get("has_builtin_synthetic"):
        parts.append(
            "Note: Builtin scenarios are synthetic local slices (builtin-*-style), "
            "NOT official downloaded LoCoMo/LongMemEval corpora."
        )

    b_headers, b_rows = _breakdown_rows(results)
    if b_rows and len(b_headers) > 2:
        parts.append("")
        parts.append("Breakdown by Source / Attack:")
        parts.append(_render_md_table(b_headers, b_rows))

    if skipped_notes:
        parts.append("")
        parts.append("Skipped Optional Engines (zero fabricated scores):")
        parts.extend(skipped_notes)

    return _ascii_safe("\n".join(parts))


def _format_forensics_markdown(results: dict[str, Any]) -> str:
    """Build a failure-by-failure forensic Markdown report."""
    summary = results.get("summary", {})
    lines: list[str] = [
        "# ChronoArena Forensic Report",
        "",
        f"- **Generated (UTC):** `{results.get('generated_at', '')}`",
        f"- **Schema Version:** `{results.get('schema_version', '1.0')}`",
        f"- **Judge Mode:** `{results.get('judge_mode', 'heuristic')}`",
        f"- **Scenarios:** `{summary.get('scenario_count', 0)}` | **Queries:** `{summary.get('query_count', 0)}`",
        f"- **Sources:** {', '.join(f'`{s}`' for s in summary.get('sources', [])) or 'none'}",
        f"- **Attacks:** {', '.join(f'`{a}`' for a in summary.get('attacks', [])) or 'none'}",
        "",
    ]

    if summary.get("has_builtin_synthetic"):
        lines.extend(
            [
                "> **Dataset Honesty Note:** Builtin scenarios (`builtin-locomo-style`, "
                "`builtin-longmemeval-style`) are synthetic local test slices inspired by public "
                "benchmarks. They are **not** the official downloaded LoCoMo or LongMemEval corpora. "
                "Pass `--locomo <path>` and `--longmemeval <path>` to evaluate real downloaded datasets.",
                "",
            ]
        )

    lines.extend(["## Scoreboard", "", format_scoreboard(results), ""])

    lines.extend(["## Failure Forensics by Engine", ""])
    for name, data in results.get("engines", {}).items():
        lines.append(f"### {name}")
        lines.append("")
        if data.get("status") != "OK":
            lines.append(f"**Status:** `{data.get('status', 'SKIPPED')}` - {data.get('reason', 'Unavailable')}")
            lines.append("")
            continue

        failures = data.get("failures", [])
        lines.append(
            f"- **Pass Rate:** `{_fmt_pct(data.get('overall_pass_pct'))}` "
            f"(`{data.get('passed_queries', 0)}/{data.get('total_queries', 0)}`)"
        )
        lines.append(f"- **Failures:** `{len(failures)}` | **Budget Violations:** `{data.get('budget_violations', 0)}`")
        if data.get("engine_errors", 0):
            lines.append(f"- **Runtime Engine Errors:** `{data.get('engine_errors', 0)}`")
        lines.append("")

        if not failures:
            lines.append("No failures recorded on this run.")
            lines.append("")
            continue

        for idx, fail in enumerate(failures, start=1):
            label = fail.get("attack") or fail.get("category") or "general"
            snippet = str(fail.get("context_snippet", "")).replace("`", "'")
            lines.extend(
                [
                    f"#### {idx}. `{fail.get('scenario_id')}` / `{fail.get('query_id')}` (`{label}`)",
                    f"- **Source:** `{fail.get('source')}` | **Scope:** `{fail.get('scope')}` | "
                    f"**tau_query:** `{fail.get('tau_query')}` | **Expect Bypass:** `{fail.get('expect_bypass')}`",
                    f"- **Question:** {fail.get('question')}",
                    f"- **Tokens / Budget:** `{fail.get('tokens_used')}` / `{fail.get('budget')}` | "
                    f"**Latency:** `{fail.get('latency_ms')} ms` | **Bypassed:** `{fail.get('bypassed')}`",
                    f"- **Checks:** hit_expected=`{fail.get('hit_expected')}`, "
                    f"no_forbidden=`{fail.get('no_forbidden')}`, "
                    f"within_budget=`{fail.get('within_budget')}`, "
                    f"bypass_ok=`{fail.get('bypass_ok')}`",
                    f"- **Reason ({fail.get('judge_mode')}):** {fail.get('reason')}",
                    f"- **Expected:** `{fail.get('expected_substrings')}` | "
                    f"**Missing:** `{fail.get('missing_expected')}`",
                    f"- **Forbidden:** `{fail.get('forbidden_substrings')}` | "
                    f"**Leaked:** `{fail.get('leaked_forbidden')}`",
                    f"- **Context Snippet:** `{snippet}`",
                    "",
                ]
            )

    return "\n".join(lines).rstrip() + "\n"


def _render_scoreboard_png(results: dict[str, Any], out_path: Path) -> bool:
    """Render a pure black-and-white grouped bar chart if matplotlib is installed."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False

    engines_ok = [
        data for data in results.get("engines", {}).values() if data.get("status") == "OK"
    ]
    if not engines_ok:
        return False

    skipped = [
        name for name, data in results.get("engines", {}).items() if data.get("status") != "OK"
    ]
    attacks: list[str] = list(results.get("summary", {}).get("attacks", []))
    non_attack_sources: list[str] = [
        src
        for src in results.get("summary", {}).get("sources", [])
        if not src.lower().startswith("attack")
    ]

    groups: list[tuple[str, str, str]] = [("Overall", "overall", "overall")]
    for src in non_attack_sources:
        short = src.replace("builtin-", "b-").replace("-style", "")
        groups.append((short, "by_source", src))
    for atk in attacks:
        groups.append((atk.replace("_", "\n"), "by_attack", atk))

    n_groups = len(groups)
    n_engines = len(engines_ok)
    bar_width = min(0.8 / max(n_engines, 1), 0.24)
    fig_width = max(10.0, n_groups * 1.45)

    fig, ax = plt.subplots(figsize=(fig_width, 5.8), facecolor="white")
    ax.set_facecolor("white")

    # Pure grayscale fills + distinct hatches for crisp B&W print readability.
    shades = ["#111111", "#666666", "#B0B0B0", "#E5E5E5", "#333333", "#999999"]
    hatches = ["", "///", "...", "xxx", "\\\\\\", "+++"]

    xs = list(range(n_groups))
    for e_idx, data in enumerate(engines_ok):
        offsets = [x + (e_idx - (n_engines - 1) / 2.0) * bar_width for x in xs]
        values: list[float] = []
        for _label, dict_key, bucket_key in groups:
            if dict_key == "overall":
                values.append(float(data.get("overall_pass_pct", 0.0)))
            else:
                bucket = data.get(dict_key, {}).get(bucket_key)
                values.append(float(bucket["pass_pct"]) if bucket else 0.0)

        bars = ax.bar(
            offsets,
            values,
            width=bar_width * 0.92,
            color=shades[e_idx % len(shades)],
            edgecolor="black",
            linewidth=0.8,
            hatch=hatches[e_idx % len(hatches)],
            label=f"{data['name']} ({float(data.get('overall_pass_pct', 0.0)):.1f}%)",
        )
        for bar, val in zip(bars, values, strict=True):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                min(val + 1.5, 102.5),
                f"{val:.0f}",
                ha="center",
                va="bottom",
                fontsize=6.5,
                color="black",
                rotation=0,
            )

    ax.set_xticks(xs)
    ax.set_xticklabels([g[0] for g in groups], fontsize=8.5, color="black")
    ax.set_ylabel("Pass Rate (%)", fontsize=10, color="black")
    ax.set_ylim(0, 112)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.yaxis.grid(True, linestyle="--", linewidth=0.5, color="#888888", alpha=0.6)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("black")
    ax.spines["bottom"].set_color("black")
    ax.tick_params(colors="black")

    judge = results.get("judge_mode", "heuristic")
    q_count = results.get("summary", {}).get("query_count", 0)
    ax.set_title(
        f"ChronoArena Benchmark Pass Rates ({q_count} queries, judge={judge})",
        fontsize=12,
        fontweight="bold",
        color="black",
        pad=14,
    )
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.14),
        ncol=min(n_engines, 4),
        frameon=True,
        edgecolor="black",
        facecolor="white",
        fontsize=8.5,
    )

    notes: list[str] = []
    if skipped:
        notes.append("Skipped (not installed / unavailable, never plotted as 0%): " + ", ".join(skipped))
    if results.get("summary", {}).get("has_builtin_synthetic"):
        notes.append("Builtin slices are synthetic (builtin-*-style), not official LoCoMo/LongMemEval corpora.")
    if notes:
        fig.text(0.5, 0.01, " | ".join(notes), ha="center", va="bottom", fontsize=7.5, color="#222222")

    fig.tight_layout(rect=(0.0, 0.05 if notes else 0.02, 1.0, 0.98))
    fig.savefig(out_path, dpi=160, facecolor="white", edgecolor="none")
    plt.close(fig)
    return True


def write_reports(results: dict[str, Any], out_dir: str | Path) -> dict[str, Path]:
    """Write JSON results, forensic Markdown report, and optional B&W scoreboard PNG."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)

    json_path = target / "chronoarena_results.json"
    json_path.write_text(json.dumps(results, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    forensics_path = target / "chronoarena_forensics.md"
    forensics_path.write_text(_format_forensics_markdown(results), encoding="utf-8")

    written: dict[str, Path] = {
        "json": json_path,
        "forensics_md": forensics_path,
    }

    png_path = target / "chronoarena_scoreboard.png"
    if _render_scoreboard_png(results, png_path):
        written["scoreboard_png"] = png_path

    return written
