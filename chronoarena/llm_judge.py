"""Deterministic substring and optional LLM-as-judge scoring for ChronoArena."""

from __future__ import annotations

from typing import Any

from .interfaces import EngineResponse, Query

_JUDGE_SYSTEM_PROMPT = (
    "You are a strict, impartial memory benchmark grader. "
    "Given a question, retrieved memory context, required expected facts, "
    "and forbidden/stale/leaked facts, return ONLY a JSON object with keys:\n"
    '{"hit_expected": true|false, "no_forbidden": true|false, "reason": "short explanation"}.\n'
    "Mark hit_expected=true ONLY if every expected fact is clearly supported by the context. "
    "Mark no_forbidden=true ONLY if none of the forbidden facts appear or are endorsed."
)


def _heuristic_eval(query: Query, resp: EngineResponse) -> dict[str, Any]:
    """Run deterministic case-insensitive substring, budget, and bypass checks."""
    ctx_lower = (resp.context or "").lower()
    missing_expected = [s for s in query.expected_substrings if s.lower() not in ctx_lower]
    leaked_forbidden = [s for s in query.forbidden_substrings if s.lower() in ctx_lower]

    hit_expected = not missing_expected
    no_forbidden = not leaked_forbidden
    within_budget = resp.tokens_used <= query.budget
    bypass_ok = (resp.bypassed and resp.tokens_used == 0) if query.expect_bypass else True
    passed = hit_expected and no_forbidden and within_budget and bypass_ok

    reasons: list[str] = []
    if missing_expected:
        reasons.append(f"missing={missing_expected}")
    if leaked_forbidden:
        reasons.append(f"leaked={leaked_forbidden}")
    if not within_budget:
        reasons.append(f"over_budget={resp.tokens_used}>{query.budget}")
    if not bypass_ok:
        reasons.append(
            f"bypass_expected_but_got(bypassed={resp.bypassed}, tokens_used={resp.tokens_used})"
        )

    return {
        "passed": passed,
        "hit_expected": hit_expected,
        "no_forbidden": no_forbidden,
        "within_budget": within_budget,
        "bypass_ok": bypass_ok,
        "judge_mode": "heuristic",
        "reason": "; ".join(reasons) if reasons else "all checks passed",
    }


def score_response(
    query: Query,
    resp: EngineResponse,
    llm_client: Any = None,
) -> dict[str, Any]:
    """Score an :class:`EngineResponse` against a :class:`Query`.

    When ``llm_client`` is ``None`` (or lacks ``.chat_json``), uses deterministic
    case-insensitive substring checks plus token-budget and CNE-bypass checks.
    When ``llm_client`` exposes ``.chat_json(system, user)``, delegates semantic
    ``hit_expected`` and ``no_forbidden`` judgment to the LLM while still
    enforcing ``within_budget`` and ``bypass_ok`` programmatically. If the LLM
    call raises or returns an invalid object, falls back cleanly to heuristic
    scoring and records the error in ``reason``.
    """
    heuristic = _heuristic_eval(query, resp)
    if llm_client is None or not hasattr(llm_client, "chat_json"):
        return heuristic

    user_prompt = (
        f"Question: {query.question}\n"
        f"Expected facts (all required): {query.expected_substrings}\n"
        f"Forbidden facts (none allowed): {query.forbidden_substrings}\n"
        f"Retrieved context:\n{resp.context or '<empty>'}\n"
    )
    try:
        verdict = llm_client.chat_json(_JUDGE_SYSTEM_PROMPT, user_prompt)
        if not isinstance(verdict, dict):
            raise TypeError(f"Expected dict from chat_json, got {type(verdict).__name__}")
        hit_expected = bool(verdict.get("hit_expected", heuristic["hit_expected"]))
        no_forbidden = bool(verdict.get("no_forbidden", heuristic["no_forbidden"]))
        llm_reason = str(verdict.get("reason") or "").strip()

        within_budget = heuristic["within_budget"]
        bypass_ok = heuristic["bypass_ok"]
        passed = hit_expected and no_forbidden and within_budget and bypass_ok

        notes: list[str] = []
        if llm_reason:
            notes.append(llm_reason)
        if not within_budget:
            notes.append(f"over_budget={resp.tokens_used}>{query.budget}")
        if not bypass_ok:
            notes.append(
                f"bypass_expected_but_got(bypassed={resp.bypassed}, tokens_used={resp.tokens_used})"
            )
        return {
            "passed": passed,
            "hit_expected": hit_expected,
            "no_forbidden": no_forbidden,
            "within_budget": within_budget,
            "bypass_ok": bypass_ok,
            "judge_mode": "llm",
            "reason": "; ".join(notes) if notes else "llm judge passed",
        }
    except Exception as exc:  # noqa: BLE001 — intentional fallback for unreachable judge APIs
        heuristic["reason"] = f"{heuristic['reason']} (llm_judge fallback: {type(exc).__name__}: {exc})"
        return heuristic
