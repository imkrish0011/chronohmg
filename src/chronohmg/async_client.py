"""Zero-dependency ``asyncio`` wrapper around :class:`ChronoMemory` for async backends."""

from __future__ import annotations

import asyncio
from typing import Any

from .client import ChronoMemory, MemoryHit
from .models import (
    BlameInfo,
    CompactReport,
    IngestAction,
    IngestResult,
    LifecycleState,
    MemoryNode,
    RecallResult,
    RollbackReport,
)


class AsyncChronoMemory:
    """Thread-offloaded async facade for FastAPI, Starlette, LangGraph, and async agents."""

    def __init__(self, client: ChronoMemory) -> None:
        self._client = client

    def __repr__(self) -> str:
        return f"AsyncChronoMemory({self._client!r})"

    async def __aenter__(self) -> AsyncChronoMemory:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the wrapped :class:`ChronoMemory` store off the event loop."""
        await asyncio.to_thread(self._client.close)

    async def add(self, content: str | list[dict[str, Any]], **kwargs: Any) -> IngestResult:
        """Asynchronously ingest a string or chat message list."""
        return await asyncio.to_thread(self._client.add, content, **kwargs)

    async def add_many(self, items: list[Any], **kwargs: Any) -> list[IngestResult]:
        """Asynchronously batch-ingest multiple strings, chat lists, dicts, or tuples."""
        return await asyncio.to_thread(self._client.add_many, items, **kwargs)

    async def search(self, query: str, **kwargs: Any) -> list[MemoryHit]:
        """Asynchronously search scoped memory returning ranked :class:`MemoryHit` objects."""
        return await asyncio.to_thread(self._client.search, query, **kwargs)

    async def context(self, query: str, **kwargs: Any) -> RecallResult:
        """Asynchronously retrieve CNE-gated, budgeted context."""
        return await asyncio.to_thread(self._client.context, query, **kwargs)

    async def inject(
        self,
        messages: list[dict[str, str]],
        query: str | None = None,
        **kwargs: Any,
    ) -> list[dict[str, str]]:
        """Asynchronously prepend active memory only when CNE approves retrieval."""
        return await asyncio.to_thread(self._client.inject, messages, query, **kwargs)

    async def get(self, mem_id: str) -> MemoryNode | None:
        """Asynchronously fetch a single :class:`MemoryNode` by ID."""
        return await asyncio.to_thread(self._client.get, mem_id)

    async def get_all(
        self,
        *,
        state: LifecycleState | str | None = "active",
        **kwargs: Any,
    ) -> list[MemoryNode]:
        """Asynchronously list filtered memory nodes."""
        return await asyncio.to_thread(self._client.get_all, state=state, **kwargs)

    async def update(self, mem_id: str, text: str, **kwargs: Any) -> IngestAction:
        """Asynchronously supersede a memory node while preserving lineage."""
        return await asyncio.to_thread(self._client.update, mem_id, text, **kwargs)

    async def delete(self, mem_id: str, **kwargs: Any) -> bool:
        """Asynchronously soft-delete a single memory node."""
        return await asyncio.to_thread(self._client.delete, mem_id, **kwargs)

    async def delete_all(self, **kwargs: Any) -> int:
        """Asynchronously soft-delete all active memories inside a scope (requires ``confirm=True``)."""
        return await asyncio.to_thread(self._client.delete_all, **kwargs)

    async def feedback(self, mem_id: str, direction: str, **kwargs: Any) -> MemoryNode | None:
        """Asynchronously record Beta feedback on a memory node."""
        return await asyncio.to_thread(self._client.feedback, mem_id, direction, **kwargs)

    async def history(self, mem_id: str) -> BlameInfo | None:
        """Asynchronously fetch provenance and Beta history for ``mem_id``."""
        return await asyncio.to_thread(self._client.history, mem_id)

    async def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Asynchronously run surgical taint rollback for ``turn_id``."""
        return await asyncio.to_thread(self._client.undo_turn, turn_id, dry_run=dry_run)

    async def timetravel(self, tau: float, **kwargs: Any) -> list[MemoryNode]:
        """Asynchronously reconstruct active state at logical clock ``tau``."""
        return await asyncio.to_thread(self._client.timetravel, tau, **kwargs)

    async def explain(self, query: str, **kwargs: Any) -> dict[str, Any]:
        """Asynchronously inspect the non-mutating recall explain plan."""
        return await asyncio.to_thread(self._client.explain, query, **kwargs)

    async def compact(self, *, force: bool = False) -> CompactReport:
        """Asynchronously compact stale hot memories to the cold SHA-256 archive."""
        return await asyncio.to_thread(self._client.compact, force=force)

    async def verify_archive(self) -> tuple[bool, int, str]:
        """Asynchronously verify SHA-256 hash-chain integrity of the cold archive."""
        return await asyncio.to_thread(self._client.verify_archive)

    async def export_data(self, **kwargs: Any) -> dict[str, Any]:
        """Asynchronously export a portable JSON-serializable snapshot."""
        return await asyncio.to_thread(self._client.export_data, **kwargs)

    async def import_data(self, snapshot: dict[str, Any], **kwargs: Any) -> dict[str, int]:
        """Asynchronously import a portable snapshot."""
        return await asyncio.to_thread(self._client.import_data, snapshot, **kwargs)

    async def execute_tool(
        self,
        name: str,
        arguments: dict[str, Any] | str | None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Asynchronously dispatch a self-editing agent tool call."""
        return await asyncio.to_thread(self._client.execute_tool, name, arguments, **kwargs)

    async def stats(self) -> dict[str, Any]:
        """Asynchronously retrieve tier counts and efficiency stats."""
        return await asyncio.to_thread(self._client.stats)
