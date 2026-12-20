"""Pluggable structural typing contracts (``typing.Protocol``) for ChronoHMG components."""

from __future__ import annotations

from typing import Protocol

from .models import CandidateDraft


class Embedder(Protocol):
    """Maps document propositions and search queries into fixed-size float vectors."""

    model_id: str
    dim: int

    def embed_doc(self, text: str) -> list[float]:
        """Embed a stored memory proposition into a float vector of length ``dim``."""
        ...

    def embed_query(self, query: str) -> list[float]:
        """Embed a retrieval query into a float vector of length ``dim``."""
        ...


class Extractor(Protocol):
    """Extracts atomic :class:`CandidateDraft` propositions from raw turn text."""

    def extract(self, text: str, scope: str) -> list[CandidateDraft]:
        """Return zero or more candidate memory drafts extracted from ``text``."""
        ...


class CNEGate(Protocol):
    """Context Necessity Estimator deciding whether retrieval is needed for a query."""

    def needs_memory(self, query: str, known_terms: set[str]) -> tuple[bool, float]:
        """Return ``(should_retrieve, confidence)`` for ``query``."""
        ...


class TokenCounter(Protocol):
    """Counts prompt tokens to enforce the hard knapsack token budget ``B``."""

    def count(self, text: str) -> int:
        """Return the integer token count estimate for ``text``."""
        ...


class ConflictJudge(Protocol):
    """Optional semantic judge refining same-slot or high-similarity conflict verdicts."""

    def classify(self, old_pi: str, new_pi: str, context: str) -> str:
        """Return one of: ``'corroborate'``, ``'contradict'``, ``'replace'``, or ``'coexist'``."""
        ...
