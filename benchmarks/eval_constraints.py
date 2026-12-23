"""Evaluate ChronoHMG's shared constraint detector on holdout & real-world logs.

Evaluates:
  1. ``tests/fixtures/constraint_holdout.json`` (40 clean EN + Hinglish items)
  2. ``tests/fixtures/constraint_holdout_messy.json`` (36 synthetic messy paraphrases —
     typos, Hinglish code-switching, debugging turns, and narrative traps; NOT real
     human transcripts)
  3. Optional ``--real-dir <path>`` pointing at your own anonymized Claude Code /
     Cursor / Codex ``.jsonl`` transcripts (each line either ``{"text": ..., "constraint": true|false}``
     for labeled scoring, or plain session events to audit extraction rate).

Reports Precision, Recall, False-Positive Rate (FPR), F1, and exact FP/FN failure modes.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if (_ROOT / "src").is_dir() and str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

from chronohmg.constraints import is_constraint_sentence


def _score_items(items: list[dict[str, Any]], label: str) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    false_positives: list[dict[str, str]] = []
    false_negatives: list[dict[str, str]] = []

    for row in items:
        text = str(row["text"])
        gold = bool(row["constraint"])
        pred = is_constraint_sentence(text)
        kind = str(row.get("kind", "unknown"))
        lang = str(row.get("lang", "unknown"))
        if gold and pred:
            tp += 1
        elif not gold and pred:
            fp += 1
            false_positives.append({"text": text, "kind": kind, "lang": lang})
        elif not gold and not pred:
            tn += 1
        else:
            fn += 1
            false_negatives.append({"text": text, "kind": kind, "lang": lang})

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    return {
        "suite": label,
        "count": len(items),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "fpr": round(fpr, 4),
        "f1": round(f1, 4),
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def _scan_real_dir(real_dir: Path) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Load anonymized JSONL logs: labeled rows score P/R/FPR; unlabeled rows summarize trigger rate."""
    labeled: list[dict[str, Any]] = []
    unlabeled_total = 0
    unlabeled_triggered = 0
    files = sorted(real_dir.rglob("*.jsonl"))
    for fp in files:
        for line in fp.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            text = obj.get("text") or obj.get("message") or obj.get("content")
            if isinstance(text, list):
                text = " ".join(str(x.get("text", "")) for x in text if isinstance(x, dict))
            if not isinstance(text, str) or not text.strip():
                continue
            if "constraint" in obj:
                labeled.append({
                    "text": text,
                    "constraint": bool(obj["constraint"]),
                    "kind": str(obj.get("kind", "real")),
                    "lang": str(obj.get("lang", "unknown")),
                })
            else:
                unlabeled_total += 1
                if is_constraint_sentence(text):
                    unlabeled_triggered += 1

    scored = _score_items(labeled, f"real-labeled ({real_dir})") if labeled else None
    meta = {
        "real_dir": str(real_dir),
        "files_scanned": len(files),
        "labeled_rows": len(labeled),
        "unlabeled_rows": unlabeled_total,
        "unlabeled_triggered": unlabeled_triggered,
        "unlabeled_trigger_rate": round(unlabeled_triggered / unlabeled_total, 4) if unlabeled_total else 0.0,
    }
    return scored, meta


def _render_md(report: dict[str, Any]) -> str:
    lines = [
        "# Constraint Detector Evaluation Report",
        "",
        f"- **Generated (UTC):** `{report['generated_at']}`",
        "",
        "> **Honesty Note:** Both built-in suites (`clean_holdout_40` and `messy_synthetic_36`) are **synthetic** test sets crafted to probe robustness (typos, Hinglish code-switching, debugging turns, and narrative traps). They are **not** real human coding-agent transcripts. Pass `--real-dir <path>` to evaluate your own anonymized Claude Code / Cursor / Codex `.jsonl` logs.",
        "",
        "## Summary Metrics",
        "",
        "| Suite | N | TP | FP | TN | FN | Precision | Recall | FPR | F1 |",
        "|-------|---|----|----|----|----|-----------|--------|-----|----|",
    ]
    for s in report["suites"]:
        lines.append(
            f"| {s['suite']} | {s['count']} | {s['tp']} | {s['fp']} | {s['tn']} | {s['fn']} | "
            f"{s['precision']:.3f} | {s['recall']:.3f} | {s['fpr']:.3f} | {s['f1']:.3f} |"
        )

    for s in report["suites"]:
        lines.extend(["", f"## Failure Modes — `{s['suite']}`", ""])
        if not s["false_positives"] and not s["false_negatives"]:
            lines.append("- None (0 FP, 0 FN).")
            continue
        if s["false_negatives"]:
            lines.append(f"### False Negatives ({len(s['false_negatives'])} missed constraints)")
            for item in s["false_negatives"]:
                lines.append(f"- `[{item['lang']} / {item['kind']}]` {item['text']}")
        if s["false_positives"]:
            lines.append(f"### False Positives ({len(s['false_positives'])} over-triggered non-constraints)")
            for item in s["false_positives"]:
                lines.append(f"- `[{item['lang']} / {item['kind']}]` {item['text']}")

    if report.get("real_meta"):
        rm = report["real_meta"]
        lines.extend([
            "",
            "## Unlabeled Real-Transcript Audit",
            f"- Directory: `{rm['real_dir']}` ({rm['files_scanned']} `.jsonl` files)",
            f"- Unlabeled utterances: `{rm['unlabeled_rows']}` | Triggered: `{rm['unlabeled_triggered']}` (`{rm['unlabeled_trigger_rate'] * 100:.1f}%`)",
        ])
    else:
        lines.extend([
            "",
            "## Real Transcripts Status",
            "- Not provided in this run (`--real-dir` omitted). Place anonymized Claude Code / Cursor / Codex `.jsonl` logs locally and run:",
            "  `PYTHONPATH=src:. python3 benchmarks/eval_constraints.py --real-dir data/real_sessions`",
        ])

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate shared constraint detector on holdout & real logs.")
    parser.add_argument("--clean", type=Path, default=_ROOT / "tests/fixtures/constraint_holdout.json")
    parser.add_argument("--messy", type=Path, default=_ROOT / "tests/fixtures/constraint_holdout_messy.json")
    parser.add_argument("--real-dir", type=Path, default=None, help="Optional folder of anonymized .jsonl transcripts.")
    parser.add_argument("--out-dir", type=Path, default=_ROOT / "reports")
    args = parser.parse_args(argv)

    suites: list[dict[str, Any]] = []
    if args.clean.exists():
        suites.append(_score_items(json.loads(args.clean.read_text(encoding="utf-8")), "clean_holdout_40 (synthetic)"))
    if args.messy.exists():
        suites.append(_score_items(json.loads(args.messy.read_text(encoding="utf-8")), "messy_synthetic_36 (synthetic)"))

    real_meta: dict[str, Any] | None = None
    if args.real_dir is not None:
        if not args.real_dir.exists():
            print(f"Error: --real-dir not found: {args.real_dir}")
            return 2
        real_scored, real_meta = _scan_real_dir(args.real_dir)
        if real_scored is not None:
            suites.append(real_scored)

    report: dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "suites": suites,
        "real_meta": real_meta,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.out_dir / "constraint_eval_results.json"
    md_path = args.out_dir / "constraint_eval_report.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(_render_md(report), encoding="utf-8")

    print(md_path.read_text(encoding="utf-8"))
    print(f"Wrote: {json_path}")
    print(f"Wrote: {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
