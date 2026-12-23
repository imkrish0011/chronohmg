"""Ready-to-run harness for evaluating ChronoHMG on real public benchmarks & rivals.

This script never fabricates benchmark scores. When external corpora (LoCoMo,
LongMemEval) or optional packages (``mem0ai``, ``graphiti-core``, ``zep-python``,
``fastembed``, ``sentence-transformers``) or LLM judge credentials are missing, it
prints exact setup commands and skips them cleanly.

Examples (run on your own machine with network + optional packages):
    # 1. Inspect available vs. skipped engines
    PYTHONPATH=src:. python3 benchmarks/run_real_benchmarks.py --check

    # 2. Run real LoCoMo + LongMemEval with local Ollama or Gemini/OpenAI-compatible LLM judge
    PYTHONPATH=src:. python3 benchmarks/run_real_benchmarks.py \\
        --locomo data/locomo10.json \\
        --longmemeval data/longmemeval_oracle.json \\
        --llm-url https://generativelanguage.googleapis.com/v1beta/openai/ \\
        --llm-model gemini-2.5-flash \\
        --llm-api-key "$GEMINI_API_KEY" \\
        --fastembed \\
        --out-dir reports/real_chronoarena
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

_OPTIONAL_PACKAGES: dict[str, str] = {
    "mem0": "pip install mem0ai",
    "graphiti_core": "pip install graphiti-core",
    "zep_python": "pip install zep-python",
    "fastembed": "pip install fastembed",
    "sentence_transformers": "pip install sentence-transformers",
    "openai": "pip install openai",
}


def _print_environment_status(locomo: Path | None, longmemeval: Path | None) -> dict[str, bool]:
    print("=== ChronoHMG Real Benchmark Environment Check ===")
    status: dict[str, bool] = {}
    for mod, hint in _OPTIONAL_PACKAGES.items():
        present = importlib.util.find_spec(mod) is not None
        status[mod] = present
        label = "INSTALLED" if present else f"MISSING ({hint})"
        print(f"  - {mod:22s}: {label}")

    for label, path, dl_hint in [
        ("LoCoMo corpus", locomo, "https://github.com/snap-research/locomo (save locomo10.json)"),
        ("LongMemEval corpus", longmemeval, "https://github.com/xiaowu0162/LongMemEval (save longmemeval_oracle.json)"),
    ]:
        ok = path is not None and path.exists()
        status[label] = ok
        print(f"  - {label:22s}: {'FOUND ' + str(path) if ok else 'NOT PROVIDED (' + dl_hint + ')'}")

    has_llm = bool(os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY"))
    status["llm_env"] = has_llm
    print(f"  - {'LLM judge API key':22s}: {'SET in env' if has_llm else 'NOT SET (pass --llm-url/--llm-model/--llm-api-key)'}")
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ChronoArena on real public datasets, rivals, and LLM judge.")
    parser.add_argument("--check", action="store_true", help="Print installed dependencies and dataset setup guide.")
    parser.add_argument("--locomo", type=Path, default=None, help="Path to downloaded LoCoMo JSON (e.g. locomo10.json).")
    parser.add_argument("--longmemeval", type=Path, default=None, help="Path to downloaded LongMemEval JSON/JSONL.")
    parser.add_argument("--llm-url", default=None, help="OpenAI-compatible base URL (Ollama, Gemini, OpenAI, Groq).")
    parser.add_argument("--llm-model", default=None, help="Model name for LLM judge/extractor.")
    parser.add_argument("--llm-api-key", default=None, help="API key (defaults to LLM_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY).")
    parser.add_argument("--fastembed", action="store_true", help="Enable ChronoHMG FastEmbed dense embedder comparison.")
    parser.add_argument("--no-builtin", action="store_true", help="Skip synthetic builtin slices when real corpora are passed.")
    parser.add_argument("--run-ablation", action="store_true", help="Also run benchmarks/ablation.py on the same corpora.")
    parser.add_argument("--out-dir", type=Path, default=Path("reports/real_chronoarena"), help="Output directory.")
    args = parser.parse_args(argv)

    env_status = _print_environment_status(args.locomo, args.longmemeval)
    if args.check:
        return 0

    if args.locomo is None and args.longmemeval is None:
        print("\nNote: Neither --locomo nor --longmemeval was provided.")
        print("Download the official corpora first, then re-run with --locomo and/or --longmemeval.")
        print("No scores were fabricated or written.")
        return 0

    api_key = args.llm_api_key or os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY")
    cmd = [sys.executable, "-m", "chronoarena", "run", "--out-dir", str(args.out_dir)]
    if args.locomo is not None:
        if not args.locomo.exists():
            print(f"Error: LoCoMo file not found: {args.locomo}")
            return 2
        cmd.extend(["--locomo", str(args.locomo)])
    if args.longmemeval is not None:
        if not args.longmemeval.exists():
            print(f"Error: LongMemEval file not found: {args.longmemeval}")
            return 2
        cmd.extend(["--longmemeval", str(args.longmemeval)])
    if args.no_builtin:
        cmd.append("--no-builtin")
    if args.fastembed and env_status.get("fastembed"):
        cmd.append("--fastembed")
    elif args.fastembed:
        print("Warning: --fastembed requested but 'fastembed' is not installed; skipping dense embedder.")

    if args.llm_url and args.llm_model:
        cmd.extend(["--llm-url", args.llm_url, "--llm-model", args.llm_model])
        if api_key:
            cmd.extend(["--llm-api-key", api_key])
    else:
        cmd.append("--offline")
        print("Note: Running heuristic judge (--offline). Pass --llm-url and --llm-model for LLM-as-judge mode.")

    env = dict(os.environ)
    src_path = str(_ROOT / "src")
    env["PYTHONPATH"] = os.pathsep.join([src_path, str(_ROOT), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)

    print("\nExecuting:", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(_ROOT), env=env)
    if rc != 0:
        return rc

    if args.run_ablation:
        ab_cmd = [sys.executable, str(_ROOT / "benchmarks" / "ablation.py"), "--out-dir", str(args.out_dir)]
        if args.locomo is not None:
            ab_cmd.extend(["--locomo", str(args.locomo)])
        if args.longmemeval is not None:
            ab_cmd.extend(["--longmemeval", str(args.longmemeval)])
        if args.no_builtin:
            ab_cmd.append("--no-builtin")
        print("\nExecuting:", " ".join(ab_cmd))
        return subprocess.call(ab_cmd, cwd=str(_ROOT), env=env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
