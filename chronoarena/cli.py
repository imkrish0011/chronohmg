"""Command-line interface for ChronoArena benchmarks."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if importlib.util.find_spec("chronohmg") is None:
    _local_src = Path(__file__).resolve().parent.parent / "src"
    if (_local_src / "chronohmg").is_dir():
        sys.path.insert(0, str(_local_src))

from chronohmg.adapters import OpenAICompatClient

from .adapters import build_engines
from .attacks import ATTACK_SUITES, generate_attack_scenarios
from .datasets import load_builtin_scenarios, load_locomo_json, load_longmemeval_json
from .interfaces import Scenario
from .report import _ascii_safe, format_scoreboard, write_reports
from .runner import run_arena


def _parse_attacks(raw_values: Sequence[str] | None) -> list[str] | None:
    """Parse ``--attacks`` tokens (supporting space- or comma-separated names, or ``none``)."""
    if raw_values is None:
        return None
    tokens: list[str] = []
    for raw in raw_values:
        for item in raw.split(","):
            cleaned = item.strip().lower()
            if cleaned:
                tokens.append(cleaned)
    if not tokens or tokens == ["none"]:
        return []
    if tokens == ["all"]:
        return list(ATTACK_SUITES)
    unknown = [t for t in tokens if t not in ATTACK_SUITES]
    if unknown:
        valid = ", ".join(ATTACK_SUITES)
        raise ValueError(f"Unknown attack suite(s): {', '.join(unknown)}. Valid: {valid}, all, none")
    return tokens


def _make_llm_client(args: argparse.Namespace) -> Any:
    """Construct an OpenAI-compatible client only when live LLM flags are provided."""
    if getattr(args, "offline", False):
        return None
    if args.llm_url or args.llm_model or args.llm_api_key:
        return OpenAICompatClient(
            base_url=args.llm_url,
            model=args.llm_model,
            api_key=args.llm_api_key,
        )
    return None


def _build_parser() -> argparse.ArgumentParser:
    """Build the ``python -m chronoarena`` argument parser."""
    parser = argparse.ArgumentParser(
        prog="chronoarena",
        description="ChronoArena: honest, reproducible memory benchmark & red-team suite.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list-engines", help="List available and optional skipped memory engines.")
    list_p.add_argument("--fastembed", action="store_true", help="Enable optional FastEmbed backend for ChronoHMG.")
    list_p.add_argument("--llm-url", default=None, help="OpenAI-compatible base URL (e.g. Ollama/Gemini/Groq).")
    list_p.add_argument("--llm-model", default=None, help="Model name for OpenAI-compatible endpoint.")
    list_p.add_argument("--llm-api-key", default=None, help="API key for OpenAI-compatible endpoint.")
    list_p.add_argument("--no-optional", action="store_true", help="Hide optional third-party rival adapters.")

    run_p = sub.add_parser("run", help="Run ChronoArena benchmarks and write JSON/Markdown/PNG reports.")
    run_p.add_argument(
        "--offline",
        action="store_true",
        help="Force fully offline heuristic mode (no LLM network calls).",
    )
    run_p.add_argument(
        "--attacks",
        nargs="+",
        default=None,
        help="Attack suites to run (comma- or space-separated). Default: all 6. Use 'none' to disable.",
    )
    run_p.add_argument("--locomo", type=Path, default=None, help="Path to a downloaded LoCoMo JSON file.")
    run_p.add_argument(
        "--longmemeval",
        type=Path,
        default=None,
        help="Path to a downloaded LongMemEval JSON/JSONL file.",
    )
    run_p.add_argument("--no-builtin", action="store_true", help="Skip builtin synthetic slices.")
    run_p.add_argument("--llm-url", default=None, help="OpenAI-compatible base URL (e.g. http://127.0.0.1:11434/v1).")
    run_p.add_argument("--llm-model", default=None, help="LLM model name (e.g. qwen2.5:3b).")
    run_p.add_argument("--llm-api-key", default=None, help="LLM API key (optional for local Ollama).")
    run_p.add_argument("--fastembed", action="store_true", help="Enable optional FastEmbed backend for ChronoHMG.")
    run_p.add_argument("--no-optional", action="store_true", help="Skip optional third-party rival adapters.")
    run_p.add_argument(
        "--out-dir",
        type=Path,
        default=Path("reports/chronoarena"),
        help="Output directory for JSON, forensics Markdown, and B&W PNG.",
    )
    run_p.add_argument("--seed", type=int, default=42, help="Deterministic seed for attack scenario generation.")
    return parser


def _cmd_list_engines(args: argparse.Namespace) -> int:
    """Handle ``list-engines`` subcommand."""
    llm_client = None
    if args.llm_url or args.llm_model or args.llm_api_key:
        llm_client = OpenAICompatClient(
            base_url=args.llm_url,
            model=args.llm_model,
            api_key=args.llm_api_key,
        )
    mode = "llm" if llm_client is not None else "offline"
    engines = build_engines(
        mode=mode,
        llm_client=llm_client,
        use_fastembed=args.fastembed,
        include_optional=not args.no_optional,
    )
    try:
        print("ChronoArena Engines:")
        for engine in engines:
            if engine.available:
                status = "AVAILABLE"
                detail = ""
            else:
                reason = engine.unavailable_reason or "unavailable"
                status = "SKIPPED (not installed)" if "not installed" in reason.lower() else "SKIPPED"
                detail = f" - {reason}"
            print(_ascii_safe(f"  - {engine.name}: {status}{detail}"))
    finally:
        for engine in engines:
            close_fn = getattr(engine, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:  # noqa: BLE001 - best-effort cleanup
                    pass
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    """Handle ``run`` subcommand."""
    try:
        selected_attacks = _parse_attacks(args.attacks)
    except ValueError as exc:
        print(_ascii_safe(f"Error: {exc}"))
        return 2

    scenarios: list[Scenario] = []
    if not args.no_builtin:
        scenarios.extend(load_builtin_scenarios())

    if args.locomo is not None:
        if not args.locomo.exists():
            print(_ascii_safe(f"Error: LoCoMo file not found: {args.locomo}"))
            return 2
        scenarios.extend(load_locomo_json(args.locomo))

    if args.longmemeval is not None:
        if not args.longmemeval.exists():
            print(_ascii_safe(f"Error: LongMemEval file not found: {args.longmemeval}"))
            return 2
        scenarios.extend(load_longmemeval_json(args.longmemeval))

    if selected_attacks is None:
        scenarios.extend(generate_attack_scenarios(seed=args.seed))
    elif selected_attacks:
        scenarios.extend(generate_attack_scenarios(seed=args.seed, attacks=selected_attacks))

    if not scenarios:
        print("Error: No scenarios selected.")
        return 2

    llm_client = _make_llm_client(args)
    mode = "offline" if args.offline or llm_client is None else "llm"
    engines = build_engines(
        mode=mode,
        llm_client=llm_client,
        use_fastembed=args.fastembed,
        include_optional=not args.no_optional,
    )

    results = run_arena(engines, scenarios, llm_client=llm_client, close_engines=True)
    written = write_reports(results, args.out_dir)

    print(format_scoreboard(results))
    print("")
    print("Reports written:")
    for key, path in written.items():
        print(_ascii_safe(f"  - {key}: {path}"))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ChronoArena."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "list-engines":
        return _cmd_list_engines(args)
    if args.command == "run":
        return _cmd_run(args)
    parser.error(f"Unsupported command: {args.command}")
    return 2
