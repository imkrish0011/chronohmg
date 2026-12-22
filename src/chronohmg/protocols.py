"""Pluggable structural typing contracts (``typing.Protocol``) for ChronoHMG components."""

from __future__ import annotations

from typing import Any, Protocol

from .models import (
    BlameInfo,
    CandidateDraft,
    CompactReport,
    IngestAction,
    IngestResult,
    LifecycleState,
    MemoryNode,
    RecallResult,
    RollbackReport,
)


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


class MemoryBackend(Protocol):
    """Pluggable storage/transport backend powering :class:`chronohmg.ChronoMemory`."""

    @property
    def mode(self) -> str:
        """Short backend identifier (e.g. ``'local'``, ``'remote'``, or custom name)."""
        ...

    def add_text(
        self,
        text: str,
        *,
        scope: str,
        source_tier: str = "explicit",
        agent_id: str = "sdk",
        turn_id: str | None = None,
    ) -> IngestResult:
        """Ingest a single text snippet into ``scope``."""
        ...

    def context(
        self,
        query: str,
        *,
        scope: str,
        budget: int,
        fmt: str = "markdown",
        force: bool = False,
    ) -> RecallResult:
        """Retrieve CNE-gated, hard-budgeted prompt context."""
        ...

    def get(self, mem_id: str) -> MemoryNode | None:
        """Fetch a single memory node by ID, or ``None`` if absent."""
        ...

    def get_all(
        self,
        *,
        scope: str | None = None,
        state: LifecycleState | str | None = "active",
        category: str | None = None,
        limit: int = 100,
    ) -> list[MemoryNode]:
        """List stored memory nodes matching the provided filters."""
        ...

    def update(
        self,
        mem_id: str,
        text: str,
        *,
        category: str | None = None,
        turn_id: str | None = None,
        agent_id: str = "sdk",
    ) -> IngestAction:
        """Supersede ``mem_id`` with ``text`` while preserving replacement lineage."""
        ...

    def delete(self, mem_id: str, *, agent_id: str = "sdk", reason: str = "user_deleted") -> bool:
        """Soft-delete a single memory node."""
        ...

    def delete_all(self, *, scope: str, agent_id: str = "sdk") -> int:
        """Soft-delete every active memory inside ``scope`` and return removed count."""
        ...

    def feedback(self, mem_id: str, direction: str, *, weight: float = 1.0, agent_id: str = "sdk") -> MemoryNode | None:
        """Record corroborating (``'+'``) or refuting (``'-'``) Beta evidence."""
        ...

    def history(self, mem_id: str) -> BlameInfo | None:
        """Return provenance and Beta history for ``mem_id``."""
        ...

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Surgically roll back all effects attributed to ``turn_id``."""
        ...

    def timetravel(self, tau: float, *, scope: str) -> list[MemoryNode]:
        """Return active memory snapshot as of logical clock ``tau``."""
        ...

    def explain(
        self,
        query: str,
        *,
        scope: str,
        budget: int | None = None,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Return a non-mutating explain plan for ``query``."""
        ...

    def compact(self, *, force: bool = False) -> CompactReport:
        """Run cold-archive compaction."""
        ...

    def verify_archive(self) -> tuple[bool, int, str]:
        """Verify SHA-256 hash-chain integrity of the cold archive."""
        ...

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        """Export a portable JSON-serializable memory snapshot."""
        ...

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        """Import a portable snapshot with secret scanning."""
        ...

    def stats(self) -> dict[str, Any]:
        """Return memory tier counts, CNE bypass rate, scopes, and budget fill stats."""
        ...

    def close(self) -> None:
        """Release any open handles or connections held by the backend."""
        ...
