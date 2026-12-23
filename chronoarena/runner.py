"""Arena execution harness for ChronoArena memory benchmarks."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from .interfaces import EngineResponse, MemoryEngine, Scenario
from .llm_judge import score_response


def _percentile(values: Sequence[float], pct: float) -> float:
    """Compute a linear-interpolated percentile (returns ``0.0`` for empty input)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[low])
    weight = rank - low
    return float(ordered[low] + (ordered[high] - ordered[low]) * weight)


def _extract_snippet(context: str, leaked_forbidden: Sequence[str], max_chars: int = 360) -> str:
    """Return a bounded, single-line context excerpt centered on the first leak if present."""
    if not context:
        return "<empty>"
    flat = " ".join(context.replace("\r", " ").replace("\n", " ").split())
    if len(flat) <= max_chars:
        return flat
    if leaked_forbidden:
        lower_flat = flat.lower()
        idx = lower_flat.find(leaked_forbidden[0].lower())
        if idx >= 0:
            half = max_chars // 2
            start = max(0, idx - half)
            end = min(len(flat), start + max_chars)
            if end - start < max_chars:
                start = max(0, end - max_chars)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(flat) else ""
            return f"{prefix}{flat[start:end]}{suffix}"
    return f"{flat[:max_chars - 3]}..."


def _find_missing_expected(context: str, expected: Sequence[str]) -> list[str]:
    """Return expected substrings absent from ``context`` (case-insensitive)."""
    lower_ctx = context.lower()
    return [item for item in expected if item.lower() not in lower_ctx]


def _find_leaked_forbidden(context: str, forbidden: Sequence[str]) -> list[str]:
    """Return forbidden substrings present in ``context`` (case-insensitive)."""
    lower_ctx = context.lower()
    return [item for item in forbidden if item.lower() in lower_ctx]


def _extract_attack_name(scenario: Scenario) -> str | None:
    """Infer attack suite name from scenario source or ID, or ``None`` if non-attack."""
    src = scenario.source.strip()
    if src.lower().startswith("attack:"):
        return src.split(":", 1)[1].strip() or None
    if src.lower().startswith("attack-"):
        return src.split("-", 1)[1].strip() or None
    sid = scenario.scenario_id.strip()
    if sid.lower().startswith("attack_"):
        return sid[len("attack_"):].split("_", 1)[0].strip() or None
    return None


def _summarize_bucket(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summarize pass rate and token/latency stats for a subset of query records."""
    total = len(records)
    passed = sum(1 for r in records if r["passed"])
    return {
        "passed": passed,
        "total": total,
        "pass_pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "avg_tokens": round(sum(r["tokens_used"] for r in records) / total, 2) if total else 0.0,
        "budget_violations": sum(1 for r in records if not r["within_budget"]),
    }


def _run_single_engine(
    engine: MemoryEngine,
    scenarios: Sequence[Scenario],
    *,
    llm_client: Any = None,
) -> dict[str, Any]:
    """Execute one available engine across every scenario and compute full metrics."""
    query_records: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    by_category_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_source_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_attack_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    engine_errors = 0

    for scenario in scenarios:
        attack_name = _extract_attack_name(scenario)
        scenario_error: str | None = None

        try:
            engine.reset()
            for turn in scenario.turns:
                engine.ingest(turn)
        except Exception as exc:  # noqa: BLE001 - isolate rival/adapter crashes cleanly
            engine_errors += 1
            scenario_error = f"{type(exc).__name__}: {exc}"

        for query in scenario.queries:
            if scenario_error is not None:
                resp = EngineResponse(context="", tokens_used=0, latency_ms=0.0, bypassed=False)
                score = {
                    "passed": False,
                    "hit_expected": False,
                    "no_forbidden": True,
                    "within_budget": True,
                    "bypass_ok": not query.expect_bypass,
                    "judge_mode": "error",
                    "reason": f"Engine setup/ingest failed: {scenario_error}",
                }
            else:
                try:
                    resp = engine.recall(query)
                    score = score_response(query, resp, llm_client=llm_client)
                except Exception as exc:  # noqa: BLE001 - record crash as forensic failure
                    engine_errors += 1
                    resp = EngineResponse(context="", tokens_used=0, latency_ms=0.0, bypassed=False)
                    score = {
                        "passed": False,
                        "hit_expected": False,
                        "no_forbidden": True,
                        "within_budget": True,
                        "bypass_ok": not query.expect_bypass,
                        "judge_mode": "error",
                        "reason": f"Engine recall failed: {type(exc).__name__}: {exc}",
                    }

            missing = _find_missing_expected(resp.context, query.expected_substrings)
            leaked = _find_leaked_forbidden(resp.context, query.forbidden_substrings)
            passed = bool(score.get("passed", False))
            within_budget = bool(score.get("within_budget", resp.tokens_used <= query.budget))
            bypass_ok = bool(score.get("bypass_ok", True))

            rec: dict[str, Any] = {
                "scenario_id": scenario.scenario_id,
                "scenario_title": scenario.title,
                "source": scenario.source,
                "attack": attack_name,
                "query_id": query.query_id,
                "category": query.category,
                "scope": query.scope,
                "budget": query.budget,
                "tau_query": query.tau_query,
                "expect_bypass": query.expect_bypass,
                "tokens_used": int(resp.tokens_used),
                "latency_ms": round(float(resp.latency_ms), 3),
                "bypassed": bool(resp.bypassed),
                "passed": passed,
                "hit_expected": bool(score.get("hit_expected", False)),
                "no_forbidden": bool(score.get("no_forbidden", True)),
                "within_budget": within_budget,
                "bypass_ok": bypass_ok,
                "judge_mode": str(score.get("judge_mode", "heuristic")),
                "reason": str(score.get("reason", "")),
            }
            query_records.append(rec)
            by_category_raw[query.category].append(rec)
            by_source_raw[scenario.source].append(rec)
            if attack_name is not None:
                by_attack_raw[attack_name].append(rec)

            if not passed:
                failures.append(
                    {
                        **rec,
                        "question": query.question,
                        "expected_substrings": list(query.expected_substrings),
                        "forbidden_substrings": list(query.forbidden_substrings),
                        "missing_expected": missing,
                        "leaked_forbidden": leaked,
                        "context_snippet": _extract_snippet(resp.context, leaked),
                    }
                )

    total_queries = len(query_records)
    passed_queries = sum(1 for r in query_records if r["passed"])
    latencies = [float(r["latency_ms"]) for r in query_records]
    tokens = [int(r["tokens_used"]) for r in query_records]
    budget_violations = sum(1 for r in query_records if not r["within_budget"])

    bypass_expected_recs = [r for r in query_records if r["expect_bypass"]]
    bypass_ok_count = sum(1 for r in bypass_expected_recs if r["bypassed"] and r["tokens_used"] == 0)
    bypass_all_count = sum(1 for r in query_records if r["bypassed"])

    cne_bypass_pct: float | None
    if bypass_expected_recs:
        cne_bypass_pct = round((bypass_ok_count / len(bypass_expected_recs)) * 100.0, 2)
    else:
        cne_bypass_pct = None

    return {
        "name": engine.name,
        "status": "OK",
        "overall_pass_pct": round((passed_queries / total_queries) * 100.0, 2) if total_queries else 0.0,
        "passed_queries": passed_queries,
        "total_queries": total_queries,
        "avg_tokens": round(sum(tokens) / total_queries, 2) if total_queries else 0.0,
        "cne_bypass_pct": cne_bypass_pct,
        "cne_bypass_hits": bypass_ok_count,
        "cne_bypass_expected": len(bypass_expected_recs),
        "bypass_all_pct": round((bypass_all_count / total_queries) * 100.0, 2) if total_queries else 0.0,
        "mean_latency_ms": round(sum(latencies) / total_queries, 3) if total_queries else 0.0,
        "p95_latency_ms": round(_percentile(latencies, 95.0), 3) if total_queries else 0.0,
        "budget_violations": budget_violations,
        "budget_violation_pct": round((budget_violations / total_queries) * 100.0, 2) if total_queries else 0.0,
        "engine_errors": engine_errors,
        "by_category": {k: _summarize_bucket(v) for k, v in sorted(by_category_raw.items())},
        "by_source": {k: _summarize_bucket(v) for k, v in sorted(by_source_raw.items())},
        "by_attack": {k: _summarize_bucket(v) for k, v in sorted(by_attack_raw.items())},
        "failures": failures,
        "query_results": query_records,
    }


def run_arena(
    engines: Sequence[MemoryEngine],
    scenarios: Sequence[Scenario],
    *,
    llm_client: Any = None,
    close_engines: bool = False,
) -> dict[str, Any]:
    """Run every available engine against every scenario and return structured arena results.

    Unavailable engines (``available=False``) are recorded honestly as
    ``{"name": ..., "status": "SKIPPED", "reason": ...}`` with zero fabricated metrics.
    """
    engine_results: dict[str, dict[str, Any]] = {}
    engines_run = 0
    engines_skipped = 0

    try:
        for engine in engines:
            if not getattr(engine, "available", False):
                reason = getattr(engine, "unavailable_reason", None) or "Engine unavailable"
                engine_results[engine.name] = {
                    "name": engine.name,
                    "status": "SKIPPED",
                    "reason": str(reason),
                }
                engines_skipped += 1
                continue
            engine_results[engine.name] = _run_single_engine(engine, scenarios, llm_client=llm_client)
            engines_run += 1
    finally:
        if close_engines:
            for engine in engines:
                close_fn = getattr(engine, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:  # noqa: BLE001 - best-effort cleanup
                        pass

    sources = sorted({s.source for s in scenarios})
    categories = sorted({q.category for s in scenarios for q in s.queries})
    attacks = sorted(
        {name for s in scenarios if (name := _extract_attack_name(s)) is not None}
    )
    has_builtin = any(src.lower().startswith("builtin") for src in sources)
    total_queries = sum(len(s.queries) for s in scenarios)

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "judge_mode": "llm" if llm_client is not None else "heuristic",
        "summary": {
            "scenario_count": len(scenarios),
            "query_count": total_queries,
            "sources": sources,
            "categories": categories,
            "attacks": attacks,
            "has_builtin_synthetic": has_builtin,
            "engines_total": len(engines),
            "engines_run": engines_run,
            "engines_skipped": engines_skipped,
        },
        "scenarios": [
            {
                "scenario_id": s.scenario_id,
                "title": s.title,
                "source": s.source,
                "turn_count": len(s.turns),
                "query_count": len(s.queries),
                "description": s.description,
            }
            for s in scenarios
        ],
        "engines": engine_results,
    }
