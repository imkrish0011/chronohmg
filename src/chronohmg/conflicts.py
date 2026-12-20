"""Scope-aware Table 10 conflict classification matrix."""

from __future__ import annotations

import re

from .models import ConflictOutcome, MemoryNode, SourceTier
from .protocols import ConflictJudge

_SHIFT_RE = re.compile(
    r"(?i)\b(moved to|relocated to|switched to|migrated (?:from .+ )?to|replaced .+ with|"
    r"no longer use|stopped using|now using|now live in|upgraded to|changed .+ to|"
    r"instead of)\b"
)
_NEG_RE = re.compile(r"(?i)\b(not|never|no longer|don't|do not|hate|dislike|avoid|disable|drop|stop)\b")
_POS_RE = re.compile(r"(?i)\b(love|like|prefer|always|use|using|enable|keep|live in)\b")


def scopes_compatible(sigma_a: str, sigma_b: str, *, strict: bool = False) -> bool:
    """Compat(s1, s2) iff equal or either is 'global' (unless strict=True blocks global fallback)."""
    a = sigma_a.lower()
    b = sigma_b.lower()
    if a == b:
        return True
    if strict:
        return False
    return a == "global" or b == "global"


def intervals_overlap(
    start_a: float,
    end_a: float | None,
    start_b: float,
    end_b: float | None,
) -> bool:
    """Closed interval overlap predicate (Eq. 19, Proposition 7.2)."""
    ea = float("inf") if end_a is None else end_a
    eb = float("inf") if end_b is None else end_b
    return start_a <= eb and start_b <= ea


def has_temporal_shift_cue(text: str) -> bool:
    """Return ``True`` if ``text`` expresses an explicit transition or replacement cue."""
    return bool(_SHIFT_RE.search(text))


def _heuristic_polarity_clash(old_pi: str, new_pi: str) -> bool:
    old_neg = bool(_NEG_RE.search(old_pi))
    new_neg = bool(_NEG_RE.search(new_pi))
    old_pos = bool(_POS_RE.search(old_pi))
    new_pos = bool(_POS_RE.search(new_pi))
    if (old_pos and new_neg) or (old_neg and new_pos):
        return True
    return False


def _core_tokens(text: str) -> set[str]:
    stop = {
        "user", "i", "my", "we", "our", "is", "are", "was", "were", "in", "on", "at",
        "to", "for", "of", "the", "a", "an", "and", "or", "with", "now", "use", "using",
        "uses", "prefers", "prefer", "lives", "live", "moved", "switched", "migrated",
        "project", "backend", "primary", "all", "code", "db", "database", "job", "last",
        "week", "this", "that", "from", "changed",
    }
    return {t for t in re.findall(r"[a-z0-9_+#.-]+", text.lower()) if t not in stop and len(t) > 1}


def _can_replace(existing_tier: SourceTier, new_tier: SourceTier) -> bool:
    """Enforce trust hierarchy: untrusted never replaces; inferred cannot replace explicit/confirmed."""
    if new_tier == SourceTier.UNTRUSTED:
        return False
    if new_tier == SourceTier.INFERRED and existing_tier in (SourceTier.EXPLICIT, SourceTier.CONFIRMED):
        return False
    return True


def classify_conflict(
    existing: MemoryNode,
    new_pi: str,
    new_scope: str,
    new_slot: str | None,
    new_tau_start: float,
    new_tau_end: float | None,
    new_source_tier: SourceTier,
    *,
    is_shift_hint: bool = False,
    is_contradiction_hint: bool = False,
    enable_scoped_forks: bool = True,
    judge: ConflictJudge | None = None,
    raw_text: str = "",
    sim: float = 0.0,
) -> ConflictOutcome:
    """Exhaustive, mutually exclusive Table 10 conflict classifier."""
    compat = scopes_compatible(existing.scope, new_scope)

    # Disjoint non-global scopes touching the same slot -> ScopedFork (Thm. 10.13)
    if not compat:
        if enable_scoped_forks and new_slot and existing.slot_key == new_slot:
            return ConflictOutcome.SCOPED_FORK
        return ConflictOutcome.COEXIST

    same_slot = bool(new_slot and existing.slot_key and existing.slot_key == new_slot)

    # Exact duplicate / near-identical wording -> corroborate
    if existing.pi.strip().lower() == new_pi.strip().lower():
        return ConflictOutcome.CORROBORATE

    # Optional external LLM conflict judge if provided and slot matches or high sim
    if judge is not None and (same_slot or sim >= 0.65):
        verdict = judge.classify(existing.pi, new_pi, raw_text or new_pi).strip().lower()
        if verdict == "replace":
            return (
                ConflictOutcome.TEMPORAL_SHIFT
                if _can_replace(existing.source_tier, new_source_tier)
                else ConflictOutcome.CONTRADICTION
            )
        if verdict == "contradict":
            return ConflictOutcome.CONTRADICTION
        if verdict == "corroborate":
            return ConflictOutcome.CORROBORATE
        if verdict == "coexist":
            return ConflictOutcome.COEXIST

    # Explicit shift cue (never allowed to override higher-authority standing rules!)
    shift_cue = is_shift_hint or has_temporal_shift_cue(raw_text or new_pi)
    if same_slot and shift_cue:
        if not _can_replace(existing.source_tier, new_source_tier):
            return ConflictOutcome.CONTRADICTION
        return ConflictOutcome.TEMPORAL_SHIFT

    if is_contradiction_hint and (same_slot or sim >= 0.55):
        return ConflictOutcome.CONTRADICTION

    if same_slot:
        old_toks = _core_tokens(existing.pi)
        new_toks = _core_tokens(new_pi)
        if old_toks and new_toks:
            overlap_ratio = len(old_toks & new_toks) / max(1, min(len(old_toks), len(new_toks)))
            if overlap_ratio >= 0.70 and not _heuristic_polarity_clash(existing.pi, new_pi):
                return ConflictOutcome.CORROBORATE
            # Different value for the same slot!
            if overlap_ratio < 0.70 or _heuristic_polarity_clash(existing.pi, new_pi):
                # Check if C_2 (validity overlap) holds
                if _heuristic_polarity_clash(existing.pi, new_pi):
                    return ConflictOutcome.CONTRADICTION
                # Same slot, different value, no polarity clash -> shift only if shift_cue or explicit rule
                if intervals_overlap(existing.tau_start, existing.tau_end, new_tau_start, new_tau_end):
                    return ConflictOutcome.CONTRADICTION
                if _can_replace(existing.source_tier, new_source_tier):
                    return ConflictOutcome.TEMPORAL_SHIFT
                return ConflictOutcome.CONTRADICTION

    # Unslotted high-similarity check
    if sim >= 0.88:
        if _heuristic_polarity_clash(existing.pi, new_pi):
            return ConflictOutcome.CONTRADICTION
        return ConflictOutcome.CORROBORATE

    return ConflictOutcome.COEXIST
