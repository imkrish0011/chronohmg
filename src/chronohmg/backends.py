"""Pluggable storage and transport backends (``LocalMemoryBackend``, ``RemoteHTTPBackend``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from .config import ChronoConfig
from .models import (
    BlameInfo,
    ChronoHMGError,
    CompactReport,
    IngestAction,
    IngestResult,
    LifecycleState,
    MemoryNode,
    RecallResult,
    RollbackReport,
    SecretDetectedError,
    SourceTier,
)
from .mos import MemoryOS
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, TokenCounter


def node_from_public_dict(data: dict[str, Any], *, default_scope: str = "global") -> MemoryNode:
    """Reconstruct a :class:`MemoryNode` from ``MemoryNode.to_public_dict()`` JSON payload."""
    ev = data.get("evidence") or {}
    val = data.get("validity") or {}
    raw_state = str(data.get("state", LifecycleState.ACTIVE.value)).lower()
    raw_tier = str(data.get("source_tier", SourceTier.EXPLICIT.value)).lower()
    try:
        state = LifecycleState(raw_state)
    except ValueError:
        state = LifecycleState.ACTIVE
    try:
        tier = SourceTier(raw_tier)
    except ValueError:
        tier = SourceTier.EXPLICIT
    return MemoryNode(
        id=str(data["id"]),
        pi=str(data.get("pi", "")),
        tau_obs=float(data.get("tau_obs", 0.0)),
        obs_iso=str(data.get("obs_iso", "")),
        tau_start=float(val.get("tau_start", 0.0)),
        tau_end=float(val["tau_end"]) if val.get("tau_end") is not None else None,
        tau_upd=float(data.get("tau_upd", 0.0)),
        category=str(data.get("category", "Project")),
        layer=int(data.get("layer", 0)),
        scope=str(data.get("scope", default_scope)),
        slot_key=data.get("slot_key"),
        state=state,
        source_tier=tier,
        alpha=float(ev.get("alpha", 1.0)),
        beta=float(ev.get("beta", 1.0)),
        confidence=float(data.get("confidence", 0.5)),
        importance=float(data.get("importance", 0.5)),
        freq_count=int(data.get("freq_count", 1)),
        salience=float(data.get("salience", 0.5)),
        token_cost=int(data.get("token_cost", 1)),
        t_create=str(data.get("t_create", "")),
        agent_id=str(data.get("agent_id", "remote")),
        provenance=list(data.get("provenance") or []),
        derived_from=list(data.get("derived_from") or []),
        replaces_prev_id=data.get("replaces_prev_id"),
        prev_tau_end=data.get("prev_tau_end"),
        archived_children=int(data.get("archived_children", 0)),
    )


class LocalMemoryBackend:
    """In-process SQLite WAL backend backed directly by :class:`MemoryOS`."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        cold_log: str | Path | None = None,
        *,
        budget: int = 640,
        config: ChronoConfig | None = None,
        embedder: Embedder | None = None,
        extractor: Extractor | None = None,
        cne: CNEGate | None = None,
        token_counter: TokenCounter | None = None,
        conflict_judge: ConflictJudge | None = None,
        memory_os: MemoryOS | None = None,
    ) -> None:
        self._os = memory_os or MemoryOS(
            db_path=db_path,
            cold_log=cold_log,
            budget=budget,
            config=config,
            embedder=embedder,
            extractor=extractor,
            cne=cne,
            token_counter=token_counter,
            conflict_judge=conflict_judge,
        )

    @property
    def mode(self) -> str:
        """Return backend identifier ``'local'``."""
        return "local"

    @property
    def engine(self) -> MemoryOS:
        """Return the underlying :class:`MemoryOS` kernel instance."""
        return self._os

    @property
    def token_budget(self) -> int:
        """Return the active kernel knapsack token budget."""
        return self._os.cfg.token_budget

    def add_text(
        self,
        text: str,
        *,
        scope: str,
        source_tier: str = "explicit",
        agent_id: str = "sdk",
        turn_id: str | None = None,
    ) -> IngestResult:
        """Ingest a single text snippet via :meth:`MemoryOS.ingest`."""
        return self._os.ingest(text, turn_id=turn_id, scope=scope, agent_id=agent_id, source_tier=source_tier)

    def context(
        self,
        query: str,
        *,
        scope: str,
        budget: int,
        fmt: str = "markdown",
        force: bool = False,
    ) -> RecallResult:
        """Retrieve CNE-gated, hard-budgeted prompt context from :class:`MemoryOS`."""
        return self._os.recall(query, scope=scope, budget=budget, fmt=fmt, force_retrieve=force)

    def get(self, mem_id: str) -> MemoryNode | None:
        """Fetch a single :class:`MemoryNode` by ID."""
        return self._os.store.get_node(mem_id)

    def get_all(
        self,
        *,
        scope: str | None = None,
        state: LifecycleState | str | None = "active",
        category: str | None = None,
        limit: int = 100,
    ) -> list[MemoryNode]:
        """List stored nodes matching the optional scope, state, and category filters."""
        return self._os.list_nodes(scope=scope, state=state, category=category, limit=limit)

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
        node = self._os.store.get_node(mem_id)
        if node is None:
            raise ChronoHMGError(f"memory not found: {mem_id}")
        return self._os.replace(
            mem_id,
            text,
            turn_id=turn_id,
            scope=node.scope,
            agent_id=agent_id,
            category=category or node.category,
        )

    def delete(self, mem_id: str, *, agent_id: str = "sdk", reason: str = "user_deleted") -> bool:
        """Soft-delete a single memory node."""
        return self._os.delete(mem_id, agent_id=agent_id, reason=reason)

    def delete_all(self, *, scope: str, agent_id: str = "sdk") -> int:
        """Soft-delete every active memory inside ``scope``."""
        nodes = self._os.list_nodes(scope=scope, state=LifecycleState.ACTIVE, limit=100_000)
        removed = 0
        for node in nodes:
            if node.scope == scope and self._os.delete(node.id, agent_id=agent_id, reason="delete_all"):
                removed += 1
        return removed

    def feedback(self, mem_id: str, direction: str, *, weight: float = 1.0, agent_id: str = "sdk") -> MemoryNode | None:
        """Record corroborating (``'+'``) or refuting (``'-'``) Beta evidence."""
        return self._os.record_feedback(mem_id, direction, weight=weight, agent_id=agent_id)

    def history(self, mem_id: str) -> BlameInfo | None:
        """Return provenance and Beta history for ``mem_id``."""
        return self._os.blame(mem_id)

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Run surgical taint rollback for ``turn_id``."""
        return self._os.rollback_tainted(turn_id, dry_run=dry_run)

    def timetravel(self, tau: float, *, scope: str) -> list[MemoryNode]:
        """Reconstruct active memory state at logical clock ``tau``."""
        return self._os.snapshot_at(tau, scope=scope)

    def explain(
        self,
        query: str,
        *,
        scope: str,
        budget: int | None = None,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Return a non-mutating explain plan for ``query``."""
        return self._os.explain_recall(query, scope=scope, budget=budget, top_k=top_k)

    def compact(self, *, force: bool = False) -> CompactReport:
        """Run tiered cold-archive compaction."""
        return self._os.compact(force=force)

    def verify_archive(self) -> tuple[bool, int, str]:
        """Verify SHA-256 hash-chain integrity across ``archive.jsonl``."""
        return self._os.verify_archive()

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        """Export a portable JSON-serializable snapshot."""
        return self._os.export_snapshot(scope=scope, include_archived=include_archived)

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        """Import a portable snapshot with secret scanning and re-embedding."""
        return self._os.import_snapshot(snapshot, agent_id=agent_id)

    def stats(self) -> dict[str, Any]:
        """Return tier counts, CNE bypass rate, scopes, and budget fill stats."""
        return self._os.stats()

    def close(self) -> None:
        """Close the underlying SQLite WAL store."""
        self._os.close()


class RemoteHTTPBackend:
    """Zero-dependency HTTP backend talking to a live ``chronohmgd`` daemon with full SDK parity."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        agent_id: str = "sdk",
        default_scope: str = "global",
        timeout: float = 10.0,
    ) -> None:
        from .daemon.auth import read_local_token

        self.base_url = base_url.rstrip("/")
        self.token = token if token is not None else read_local_token()
        self.agent_id = agent_id
        self.default_scope = default_scope
        self.timeout = timeout

    @property
    def mode(self) -> str:
        """Return backend identifier ``'remote'``."""
        return "remote"

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send an authenticated HTTP JSON request to ``chronohmgd``."""
        headers: dict[str, str] = {"X-ChronoHMG-Agent": self.agent_id}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw) if raw.strip() else {}
                return parsed if isinstance(parsed, dict) else {"result": parsed}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                err = json.loads(raw)
            except json.JSONDecodeError:
                err = {"error": raw or f"HTTP {exc.code}"}
            if exc.code == 400 and isinstance(err, dict) and err.get("error") == "secret_blocked":
                raise SecretDetectedError(list(err.get("rules") or ["secret"])) from exc
            if exc.code == 404:
                raise _RemoteNotFoundError(str(err.get("error", raw))) from exc
            raise ChronoHMGError(f"Daemon HTTP {exc.code}: {err.get('error', raw)}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ChronoHMGError(f"Failed to reach chronohmgd at {self.base_url}: {exc}") from exc

    def add_text(
        self,
        text: str,
        *,
        scope: str,
        source_tier: str = "explicit",
        agent_id: str = "sdk",
        turn_id: str | None = None,
    ) -> IngestResult:
        """Ingest a single text snippet via ``POST /v1/ingest``."""
        resp = self.request(
            "POST",
            "/v1/ingest",
            {
                "text": text,
                "scope": scope,
                "source_tier": source_tier,
                "agent_id": agent_id,
                "turn_id": turn_id,
            },
        )
        actions = [IngestAction(**a) for a in (resp.get("actions") or [])]
        return IngestResult(
            turn_id=str(resp.get("turn_id", turn_id or "")),
            tau=float(resp.get("tau", 0.0)),
            actions=actions,
            redacted_rules=list(resp.get("redacted_rules") or []),
        )

    def context(
        self,
        query: str,
        *,
        scope: str,
        budget: int,
        fmt: str = "markdown",
        force: bool = False,
    ) -> RecallResult:
        """Retrieve budgeted context via ``POST /v1/recall``."""
        resp = self.request(
            "POST",
            "/v1/recall",
            {
                "query": query,
                "scope": scope,
                "budget": budget,
                "fmt": fmt,
                "force_retrieve": force,
            },
        )
        return RecallResult(**resp)

    def get(self, mem_id: str) -> MemoryNode | None:
        """Fetch a single memory node via ``GET /v1/nodes/<mem_id>``."""
        try:
            resp = self.request("GET", f"/v1/nodes/{urllib.parse.quote(mem_id, safe='')}")
        except _RemoteNotFoundError:
            return None
        node_data = resp.get("node")
        if not isinstance(node_data, dict):
            return None
        return node_from_public_dict(node_data, default_scope=self.default_scope)

    def get_all(
        self,
        *,
        scope: str | None = None,
        state: LifecycleState | str | None = "active",
        category: str | None = None,
        limit: int = 100,
    ) -> list[MemoryNode]:
        """List stored memory nodes via ``GET /v1/nodes``."""
        params: dict[str, Any] = {"limit": limit}
        if scope is not None:
            params["scope"] = scope
        if state is None:
            params["state"] = "all"
        else:
            params["state"] = state.value if isinstance(state, LifecycleState) else str(state)
        if category:
            params["category"] = category
        qs = urllib.parse.urlencode(params)
        resp = self.request("GET", f"/v1/nodes?{qs}")
        raw_nodes = resp.get("nodes") or []
        return [node_from_public_dict(item, default_scope=self.default_scope) for item in raw_nodes if isinstance(item, dict)]

    def update(
        self,
        mem_id: str,
        text: str,
        *,
        category: str | None = None,
        turn_id: str | None = None,
        agent_id: str = "sdk",
    ) -> IngestAction:
        """Supersede ``mem_id`` via ``POST /v1/replace``."""
        existing = self.get(mem_id)
        scope = existing.scope if existing is not None else self.default_scope
        cat = category or (existing.category if existing is not None else "Project")
        resp = self.request(
            "POST",
            "/v1/replace",
            {
                "slot_or_id": mem_id,
                "new_text": text,
                "scope": scope,
                "turn_id": turn_id,
                "agent_id": agent_id,
                "category": cat,
            },
        )
        return IngestAction(**resp)

    def delete(self, mem_id: str, *, agent_id: str = "sdk", reason: str = "user_deleted") -> bool:
        """Soft-delete a single node via ``DELETE /v1/nodes/<mem_id>``."""
        qs = urllib.parse.urlencode({"agent_id": agent_id, "reason": reason})
        try:
            resp = self.request("DELETE", f"/v1/nodes/{urllib.parse.quote(mem_id, safe='')}?{qs}")
        except _RemoteNotFoundError:
            return False
        return bool(resp.get("deleted", False))

    def delete_all(self, *, scope: str, agent_id: str = "sdk") -> int:
        """Soft-delete every active memory inside ``scope`` via ``POST /v1/nodes/delete-all``."""
        resp = self.request(
            "POST",
            "/v1/nodes/delete-all",
            {"scope": scope, "confirm": True, "agent_id": agent_id},
        )
        return int(resp.get("deleted", 0))

    def feedback(self, mem_id: str, direction: str, *, weight: float = 1.0, agent_id: str = "sdk") -> MemoryNode | None:
        """Record Beta feedback via ``POST /v1/feedback``."""
        try:
            resp = self.request(
                "POST",
                "/v1/feedback",
                {"mem_id": mem_id, "direction": direction, "weight": weight, "agent_id": agent_id},
            )
        except _RemoteNotFoundError:
            return None
        if not resp or "id" not in resp:
            return None
        return node_from_public_dict(resp, default_scope=self.default_scope)

    def history(self, mem_id: str) -> BlameInfo | None:
        """Fetch provenance history via ``GET /v1/blame/<mem_id>``."""
        try:
            resp = self.request("GET", f"/v1/blame/{urllib.parse.quote(mem_id, safe='')}")
        except _RemoteNotFoundError:
            return None
        return BlameInfo(**resp)

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Run surgical taint rollback via ``POST /v1/rollback``."""
        resp = self.request("POST", "/v1/rollback", {"turn_id": turn_id, "dry_run": dry_run})
        return RollbackReport(**resp)

    def timetravel(self, tau: float, *, scope: str) -> list[MemoryNode]:
        """Reconstruct active memory snapshot via ``GET /v1/timetravel``."""
        qs = urllib.parse.urlencode({"tau": tau, "scope": scope})
        resp = self.request("GET", f"/v1/timetravel?{qs}")
        raw_nodes = resp.get("nodes") or []
        return [node_from_public_dict(item, default_scope=scope) for item in raw_nodes if isinstance(item, dict)]

    def explain(
        self,
        query: str,
        *,
        scope: str,
        budget: int | None = None,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Fetch a non-mutating recall explain plan via ``POST /v1/explain``."""
        payload: dict[str, Any] = {"query": query, "scope": scope, "top_k": top_k}
        if budget is not None:
            payload["budget"] = budget
        return self.request("POST", "/v1/explain", payload)

    def compact(self, *, force: bool = False) -> CompactReport:
        """Trigger cold-archive compaction via ``POST /v1/compact``."""
        resp = self.request("POST", "/v1/compact", {"force": force})
        return CompactReport(**resp)

    def verify_archive(self) -> tuple[bool, int, str]:
        """Verify SHA-256 hash-chain integrity via ``GET /v1/verify-archive``."""
        resp = self.request("GET", "/v1/verify-archive")
        return bool(resp.get("ok")), int(resp.get("records", 0)), str(resp.get("message", ""))

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        """Export a portable JSON snapshot via ``GET /v1/export``."""
        params: dict[str, Any] = {"include_archived": "1" if include_archived else "0"}
        if scope is not None:
            params["scope"] = scope
        qs = urllib.parse.urlencode(params)
        return self.request("GET", f"/v1/export?{qs}")

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        """Import a portable snapshot via ``POST /v1/import``."""
        resp = self.request("POST", "/v1/import", {"snapshot": snapshot, "agent_id": agent_id})
        return {
            "imported": int(resp.get("imported", 0)),
            "skipped": int(resp.get("skipped", 0)),
            "blocked": int(resp.get("blocked", 0)),
        }

    def stats(self) -> dict[str, Any]:
        """Fetch daemon stats via ``GET /v1/stats``."""
        return self.request("GET", "/v1/stats")

    def handoff_save(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save a cross-agent handoff checkpoint via ``POST /v1/handoff``."""
        return self.request("POST", "/v1/handoff", payload)

    def handoff_resume(self, *, scope: str, budget: int = 480, next_agent: str = "sdk") -> dict[str, Any]:
        """Fetch the latest handoff resume packet via ``GET /v1/handoff``."""
        qs = urllib.parse.urlencode({"scope": scope, "budget": budget, "next_agent": next_agent})
        return self.request("GET", f"/v1/handoff?{qs}")

    def close(self) -> None:
        """No-op close (each stdlib HTTP call manages its own socket)."""
        return None


class _RemoteNotFoundError(ChronoHMGError):
    """Internal sentinel distinguishing HTTP 404 from other daemon errors."""
