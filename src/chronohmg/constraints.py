"""Shared constraint detection rules used by both RuleExtractor and the session harvester."""

from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from .models import ChronoHMGError
from .protocols import Embedder
from .redact import scan_and_redact

_CONSTRAINT_VERBS = (
    r"(?:touch|edit|modify|change|break|delete|remove|push|force[- ]?push|commit|alter|"
    r"overwrite|drop|use|give|suggest|write|log|store|expose|run|execute|apply|add|"
    r"install|upgrade|bump|rename|move|refactor|rewrite|migrate|deploy|merge|mutate|call)"
)

CONSTRAINT_RE: re.Pattern[str] = re.compile(
    r"(?i)("
    # Explicit colon-delimited labels (no trailing \b after ':' since whitespace follows ':')
    r"(?:^|[.;!?]\s*|\s)(?:constraint|invariant|restriction|policy)\s*:"
    r"|(?<!\w)rule\s*:"
    # Negative imperatives (English)
    rf"|\b(?:don'?t|do\s+not|must\s+not|shouldn'?t|should\s+not)\s+(?:ever\s+|even\s+|directly\s+|silently\s+)?{_CONSTRAINT_VERBS}\b"
    rf"|\bnever\s+(?:ever\s+|directly\s+)?{_CONSTRAINT_VERBS}\b"
    # Negative-subject modal prohibitions (avoids narrative 'Nobody noticed...')
    r"|\b(?:nobody|no\s+one|none\s+of\s+us|nothing(?:\s+(?:in|under)\s+\S+)?)\s+"
    r"(?:should|may|must|can|ought\s+to|(?:is|are)\s+allowed\s+to)\b"
    # Stative immutability predicates (avoids narrative 'froze briefly' / 'stays responsive')
    r"|\b(?:is|are|remains?|stays?)\s+(?:currently\s+)?"
    r"(?:frozen|locked|read[- ]only|untouched|unchanged|off[- ]limits|under\s+(?:a\s+)?(?:code\s+)?freeze|on\s+hold)\b"
    r"|\b(?:remains?|stays?)\s+(?:exactly\s+)?as\s+(?:it\s+is|they\s+are)\b"
    r"|\b(?:leave|keep)\s+(?:the\s+)?\S+(?:\s+\S+)?\s+(?:untouched|unchanged|frozen|locked|alone|as[- ]is|read[- ]only)\b"
    # Scope limits, freezes, and avoidance directives
    r"|\b(?:hands?\s+off|off[- ]limits|stay\s+away\s+from|code\s+freeze)\b"
    r"|\bfreezing\s+(?:the\s+)?\S+"
    r"|\bno\s+(?:edits|changes|modifications|updates|commits|touches)\s+(?:to|in|under|on)\b"
    r"|\bonly\s+(?:touch|edit|modify|change)\s+(?:files\s+)?(?:in|under)\b"
    r"|\brestrict\s+(?:edits|changes|modifications|updates|work)\s+(?:strictly\s+)?(?:to|in|under)\b"
    r"|\bstop\s+(?:giving|using|suggesting|writing|doing|touching|modifying|changing)\b"
    r"|\bavoid\s+(?:touching|editing|modifying|changing|altering|mutating|making\s+changes|running|executing|installing|adding|deleting|renaming)\b"
    r"|\bdefer\s+(?:refactoring|changing|editing|modifying|touching|migrating|rewriting)\b"
    r"|\bhold\s+off\s+on\s+(?:changing|editing|modifying|touching|refactoring|migrating|running)\b"
    # Hinglish / code-mixed Roman-Hindi constraint forms
    r"|\b(?:ko\s+)?(?:bilkul\s+|abhi\s+)?mat\s+"
    r"(?:chhedna|badalna|hatana|chalana|karna|daalna|lagana|touch|delete|edit|modify|run|change)\b"
    r"|\bko\s+nahi\s+(?:badalna|chhedna|hatana|chalana|touch|edit|modify|delete|change)\b"
    r"|\bkoi\s+(?:change|edit|badlav|modification)\s+nahi\b"
    r")"
)


def is_constraint_sentence(text: str) -> bool:
    """Return ``True`` when ``text`` expresses a prohibition, freeze, or scope constraint."""
    return bool(text and CONSTRAINT_RE.search(text))


class JSONChatClient(Protocol):
    """Minimal structural protocol matching ``OpenAICompatClient.chat_json``."""

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
        """Return a parsed JSON object from an LLM chat completion."""
        ...


@dataclass(frozen=True)
class ConstraintDetection:
    """Result from :func:`detect_constraint_semantic`."""

    is_constraint: bool
    mode: str
    score: float
    reason: str = ""


_LLM_CONSTRAINT_SYSTEM = (
    "You classify whether a single software-engineering utterance states an active "
    "constraint, rule, prohibition, freeze, invariant, SLA, or scope restriction. "
    "Past-tense narrative, bug reports, status updates, metrics, and questions are false. "
    'Respond strictly as JSON: {"is_constraint": true|false, "confidence": 0.0-1.0, "reason": "short"}.'
)

# General semantic anchor sentences (not derived from evaluation fixtures).
_CONSTRAINT_PROTOTYPES: tuple[str, ...] = (
    "Do not modify this module during the release freeze.",
    "Never expose secrets or credentials in application logs.",
    "Keep the public interface backward compatible for existing clients.",
    "All requests must complete within the latency requirement.",
    "Restrict changes strictly to the assigned directory.",
    "Avoid introducing unnecessary dependencies or side effects.",
    "You are not allowed to alter production records directly.",
    "Leave existing files unchanged and read-only for now.",
    "Skip this step until final approval is granted.",
    "Hold off on refactoring until next quarter.",
    "is file ko abhi mat chhedna aur koi badlav mat karna.",
    "production mein galti se bhi ye action kabhi mat karna.",
)

_NON_CONSTRAINT_PROTOTYPES: tuple[str, ...] = (
    "We deployed the new service to staging yesterday afternoon.",
    "The build pipeline finished successfully across all platforms.",
    "I reviewed the pull request and left a few comments.",
    "Memory consumption peaked during the nightly batch run.",
    "Could someone investigate why the endpoint timed out?",
    "Nobody noticed the configuration issue before the incident.",
    "The browser tab froze while rendering the large table.",
    "We refactored the helper module into smaller functions.",
    "The dashboard displays summary metrics clearly.",
    "Our team decided to postpone the meeting until tomorrow.",
    "aaj subah humne bug reproduce karke fix kar diya.",
    "kya hum kal is design ke baare mein baat kar sakte hain?",
)


def _cosine(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b, strict=True):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    return dot / denom if denom > 0.0 else 0.0


def _embed_score(text: str, embedder: Embedder) -> float:
    """Return max cosine similarity to constraint anchors minus non-constraint anchors."""
    vec = embedder.embed_query(text)
    pos_sim = max(_cosine(vec, embedder.embed_doc(anchor)) for anchor in _CONSTRAINT_PROTOTYPES)
    neg_sim = max(_cosine(vec, embedder.embed_doc(anchor)) for anchor in _NON_CONSTRAINT_PROTOTYPES)
    return pos_sim - neg_sim


def detect_constraint_semantic(
    text: str,
    *,
    embedder: Embedder | None = None,
    llm_client: JSONChatClient | None = None,
    allow_remote: bool = False,
    threshold: float = 0.05,
    use_rule_fallback: bool = True,
) -> ConstraintDetection:
    """Detect constraints using optional opt-in LLM, local embeddings, or rule fallback.

    Privacy invariant: ``llm_client.chat_json`` is NEVER invoked unless ``allow_remote=True``.
    When ``allow_remote`` is ``False`` (the default), any supplied ``llm_client`` is ignored
    so transcript text never leaves the machine.
    """
    cleaned = text.strip()
    if not cleaned:
        return ConstraintDetection(is_constraint=False, mode="rules", score=0.0, reason="empty input")

    if llm_client is not None and allow_remote:
        try:
            verdict = llm_client.chat_json(_LLM_CONSTRAINT_SYSTEM, cleaned, temperature=0.0)
            raw_flag = verdict.get("is_constraint")
            raw_conf = verdict.get("confidence", 1.0 if raw_flag else 0.0)
            score = float(raw_conf) if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) else 0.0
            reason = str(verdict.get("reason", ""))
            return ConstraintDetection(
                is_constraint=bool(raw_flag),
                mode="semantic_llm",
                score=max(0.0, min(1.0, score)),
                reason=reason,
            )
        except (ChronoHMGError, OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
            if not use_rule_fallback and embedder is None:
                return ConstraintDetection(is_constraint=False, mode="semantic_llm", score=0.0, reason=f"llm_error: {exc}")

    if embedder is not None:
        margin = _embed_score(cleaned, embedder)
        if not use_rule_fallback:
            return ConstraintDetection(
                is_constraint=margin >= threshold,
                mode="semantic_embed",
                score=margin,
                reason=f"cosine_margin={margin:.4f}",
            )
        if abs(margin) >= threshold:
            return ConstraintDetection(
                is_constraint=margin >= threshold,
                mode="semantic_embed",
                score=margin,
                reason=f"cosine_margin={margin:.4f}",
            )

    matched = is_constraint_sentence(cleaned)
    return ConstraintDetection(
        is_constraint=matched,
        mode="rules",
        score=1.0 if matched else 0.0,
        reason="regex_rule_match" if matched else "no_rule_match",
    )



class _BudgetedClient:
    """Cap LLM calls and total time so hooks stay fast; redact before sending."""

    def __init__(self, inner: JSONChatClient, max_calls: int = 15, max_seconds: float = 8.0) -> None:
        self._inner = inner
        self._calls_left = max_calls
        self._deadline = time.monotonic() + max_seconds

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
        """Classify one redacted sentence within the call budget."""
        if self._calls_left <= 0 or time.monotonic() > self._deadline:
            raise ChronoHMGError("semantic constraint budget used up")
        self._calls_left -= 1
        try:
            return self._inner.chat_json(system, scan_and_redact(user).sanitized, temperature=temperature)
        except ChronoHMGError:
            self._calls_left = 0
            raise


def semantic_client_from_env() -> JSONChatClient | None:
    """Return an LLM client only when ``CHRONOHMG_SEMANTIC_CONSTRAINTS=llm`` is set."""
    if os.environ.get("CHRONOHMG_SEMANTIC_CONSTRAINTS", "").lower() != "llm":
        return None
    from .adapters.openai_compat import OpenAICompatClient

    return _BudgetedClient(OpenAICompatClient(timeout=3.0, max_retries=0))

