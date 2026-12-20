"""Pluggable component protocols for ChronoHMG."""

from __future__ import annotations

from typing import Protocol

from .models import CandidateDraft


class Embedder(Protocol):
    model_id: str
    dim: int

    def embed_doc(self, text: str) -> list[float]: ...
    def embed_query(self, query: str) -> list[float]: ...


class Extractor(Protocol):
    def extract(self, text: str, scope: str) -> list[CandidateDraft]: ...


class CNEGate(Protocol):
    def needs_memory(self, query: str, known_terms: set[str]) -> tuple[bool, float]: ...


class TokenCounter(Protocol):
    def count(self, text: str) -> int: ...


class ConflictJudge(Protocol):
    def classify(self, old_pi: str, new_pi: str, context: str) -> str:
        """Return one of: 'corroborate' | 'contradict' | 'replace' | 'coexist'."""
        ...
