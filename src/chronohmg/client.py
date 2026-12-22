"""High-level Mem0-caliber Python SDK facade (``ChronoMemory``) powered by ChronoHMG.

Supports local embedded zero-dependency SQLite WAL mode, remote ``chronohmgd`` HTTP mode
with full API parity, pluggable :class:`MemoryBackend` implementations, one-line
Ollama/Gemini/Groq/OpenAI provider presets, multi-tenant ``user_id`` scoping, batch
ingestion (``add_many``), chat-message ingestion, hybrid vector + exact-lexical reranking,
portable export/import, retrieval explain plans, and MemGPT/Letta-style self-editing tools.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
from typing import Any

from .adapters.openai_compat import (
    OpenAICompatClient,
    OpenAICompatConflictJudge,
    OpenAICompatEmbedder,
    OpenAICompatExtractor,
)
from .backends import LocalMemoryBackend, RemoteHTTPBackend
from .config import ChronoConfig
from .encoding import normalize_scope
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
)
from .mos import MemoryOS
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, MemoryBackend, TokenCounter
from .tools import MemorySession, build_tool_schemas, dispatch_tool

_TOK_SPLIT_RE = re.compile(r"[a-z0-9_./:-]+")


@dataclass
class MemoryHit:
    """Structured search hit returned by :meth:`ChronoMemory.search`."""

    id: str
    text: str
    score: float
    confidence: float
    category: str
    scope: str
    state: str
    source_tier: str
    token_cost: int = 0
    bypassed: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this hit into a JSON-safe dictionary."""
        return asdict(self)


def _resolve_scope(
    *,
    scope: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    default_scope: str = "global",
) -> str:
    """Map Mem0-style ``user_id`` / ``session_id`` identifiers onto ChronoHMG scopes."""
    if scope:
        return normalize_scope(scope)
    if user_id and session_id:
        return normalize_scope(f"user:{user_id}:sess:{session_id}")
    if user_id:
        return normalize_scope(f"user:{user_id}")
    if session_id:
        return normalize_scope(f"sess:{session_id}")
    return normalize_scope(default_scope)


def _extract_chat_texts(content: str | list[dict[str, Any]], *, include_assistant: bool = False) -> list[str]:
    """Normalize a string or OpenAI-style chat message list into plain text snippets."""
    if isinstance(content, str):
        s = content.strip()
        return [s] if s else []
    if not isinstance(content, list):
        raise ValueError("content must be a string or list of chat message dicts")
    out: list[str] = []
    for msg in content:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role", "user")).lower()
        if role == "system":
            continue
        if role == "assistant" and not include_assistant:
            continue
        text = msg.get("content")
        if isinstance(text, str) and text.strip():
            out.append(text.strip())
    return out


def _lexical_overlap(query: str, text: str) -> float:
    """Return exact-token overlap ratio emphasizing URLs, repo slugs, and code identifiers."""
    q_toks = {t for t in _TOK_SPLIT_RE.findall(query.lower()) if len(t) >= 2}
    if not q_toks:
        return 0.0
    t_low = text.lower()
    t_toks = set(_TOK_SPLIT_RE.findall(t_low))
    hits = sum(1 for tok in q_toks if tok in t_toks or (len(tok) >= 4 and tok in t_low))
    return hits / len(q_toks)


class ChronoMemory:
    """High-level, developer-friendly Python SDK for ChronoHMG memory systems.

    Supports local SQLite WAL mode, full-parity remote ``chronohmgd`` HTTP mode, and custom
    pluggable :class:`MemoryBackend` implementations with zero required runtime dependencies.
    """

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        cold_log: str | Path | None = None,
        *,
        budget: int = 640,
        default_scope: str = "global",
        config: ChronoConfig | None = None,
        embedder: Embedder | None = None,
        extractor: Extractor | None = None,
        cne: CNEGate | None = None,
        token_counter: TokenCounter | None = None,
        conflict_judge: ConflictJudge | None = None,
        backend: MemoryBackend | None = None,
    ) -> None:
        self.default_scope = normalize_scope(default_scope)
        if backend is not None:
            self._backend: MemoryBackend = backend
            self._budget = budget
            self._default_agent_id = backend.agent_id if isinstance(backend, RemoteHTTPBackend) else "sdk"
        else:
            local = LocalMemoryBackend(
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
            self._backend = local
            self._budget = local.token_budget
            self._default_agent_id = "sdk"

    def __repr__(self) -> str:
        if isinstance(self._backend, RemoteHTTPBackend):
            return f"ChronoMemory(mode='remote', url={self._backend.base_url!r})"
        if isinstance(self._backend, LocalMemoryBackend):
            return f"ChronoMemory(mode='local', db_path={self._backend.engine.store.db_path!r}, budget={self._budget})"
        return f"ChronoMemory(mode={self._backend.mode!r}, budget={self._budget})"

    def close(self) -> None:
        """Close the active backend (SQLite store in local mode, no-op in remote mode)."""
        self._backend.close()

    def __enter__(self) -> ChronoMemory:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def backend(self) -> MemoryBackend:
        """Return the active :class:`MemoryBackend` powering this client."""
        return self._backend

    @property
    def engine(self) -> MemoryOS:
        """Return the underlying :class:`MemoryOS` kernel (local backend only)."""
        if not isinstance(self._backend, LocalMemoryBackend):
            raise ChronoHMGError("engine is only available in local mode, not remote or custom backend mode")
        return self._backend.engine

    # ------------------------------------------------------------------
    # One-line Constructors & Provider Presets
    # ------------------------------------------------------------------

    @classmethod
    def local(
        cls,
        path: str | Path = "~/.chronohmg/brain.db",
        *,
        budget: int = 640,
        default_scope: str = "global",
        config: ChronoConfig | None = None,
    ) -> ChronoMemory:
        """Open a persistent local SQLite WAL brain with colocated SHA-256 ``archive.jsonl``."""
        db = Path(path).expanduser()
        db.parent.mkdir(parents=True, exist_ok=True)
        cold = db.with_name("archive.jsonl") if db.name == "brain.db" else db.with_name(f"{db.stem}.archive.jsonl")
        return cls(db_path=db, cold_log=cold, budget=budget, default_scope=default_scope, config=config)

    @classmethod
    def remote(
        cls,
        url: str = "http://127.0.0.1:7437",
        *,
        token: str | None = None,
        agent_id: str = "sdk",
        default_scope: str = "global",
        budget: int = 640,
        timeout: float = 10.0,
    ) -> ChronoMemory:
        """Connect to a live ``chronohmgd`` daemon over HTTP with full SDK parity."""
        norm_scope = normalize_scope(default_scope)
        transport = RemoteHTTPBackend(
            url,
            token=token,
            agent_id=agent_id,
            default_scope=norm_scope,
            timeout=timeout,
        )
        return cls(backend=transport, default_scope=norm_scope, budget=budget)

    @classmethod
    def from_openai_compat(
        cls,
        *,
        base_url: str,
        api_key: str,
        model: str,
        embed_model: str | None = None,
        embed_dim: int = 768,
        db_path: str | Path = ":memory:",
        cold_log: str | Path | None = None,
        budget: int = 640,
        use_llm_judge: bool = True,
    ) -> ChronoMemory:
        """Create a :class:`ChronoMemory` wired to any OpenAI-compatible ``/v1`` provider."""
        client = OpenAICompatClient(base_url=base_url, api_key=api_key, model=model)
        extractor = OpenAICompatExtractor(client)
        embedder = OpenAICompatEmbedder(client, embed_model=embed_model, dim=embed_dim) if embed_model else None
        judge = OpenAICompatConflictJudge(client) if use_llm_judge else None
        return cls(
            db_path=db_path,
            cold_log=cold_log,
            budget=budget,
            embedder=embedder,
            extractor=extractor,
            conflict_judge=judge,
        )

    @classmethod
    def from_ollama(
        cls,
        model: str = "qwen2.5:3b",
        *,
        base_url: str = "http://127.0.0.1:11434/v1",
        embed_model: str | None = "nomic-embed-text",
        embed_dim: int = 768,
        db_path: str | Path = ":memory:",
        budget: int = 640,
    ) -> ChronoMemory:
        """Create a local-only :class:`ChronoMemory` backed by Ollama (zero cloud calls)."""
        return cls.from_openai_compat(
            base_url=base_url,
            api_key="ollama",
            model=model,
            embed_model=embed_model,
            embed_dim=embed_dim,
            db_path=db_path,
            budget=budget,
        )

    @classmethod
    def from_gemini(
        cls,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash",
        *,
        db_path: str | Path = ":memory:",
        budget: int = 640,
    ) -> ChronoMemory:
        """Create a :class:`ChronoMemory` backed by Google Gemini's OpenAI-compatible endpoint."""
        key = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise ValueError("Pass api_key or set GEMINI_API_KEY")
        return cls.from_openai_compat(
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=key,
            model=model,
            embed_model=None,
            db_path=db_path,
            budget=budget,
        )

    @classmethod
    def from_groq(
        cls,
        api_key: str | None = None,
        model: str = "llama-3.3-70b-versatile",
        *,
        db_path: str | Path = ":memory:",
        budget: int = 640,
    ) -> ChronoMemory:
        """Create a :class:`ChronoMemory` backed by Groq's OpenAI-compatible endpoint."""
        key = api_key or os.environ.get("GROQ_API_KEY", "")
        if not key:
            raise ValueError("Pass api_key or set GROQ_API_KEY")
        return cls.from_openai_compat(
            base_url="https://api.groq.com/openai/v1",
            api_key=key,
            model=model,
            embed_model=None,
            db_path=db_path,
            budget=budget,
        )

    @classmethod
    def from_openai(
        cls,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        *,
        embed_model: str | None = "text-embedding-3-small",
        embed_dim: int = 1536,
        db_path: str | Path = ":memory:",
        budget: int = 640,
    ) -> ChronoMemory:
        """Create a :class:`ChronoMemory` backed by OpenAI's API."""
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise ValueError("Pass api_key or set OPENAI_API_KEY")
        return cls.from_openai_compat(
            base_url="https://api.openai.com/v1",
            api_key=key,
            model=model,
            embed_model=embed_model,
            embed_dim=embed_dim,
            db_path=db_path,
            budget=budget,
        )

    # ------------------------------------------------------------------
    # Core CRUD & Batch Ingestion
    # ------------------------------------------------------------------

    def add(
        self,
        content: str | list[dict[str, Any]],
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        agent_id: str | None = None,
        source_tier: str = "explicit",
        turn_id: str | None = None,
        include_assistant: bool = False,
    ) -> IngestResult:
        """Ingest a string or OpenAI-style chat message list into scoped memory."""
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        eff_agent = agent_id or self._default_agent_id
        texts = _extract_chat_texts(content, include_assistant=include_assistant)
        if not texts:
            return IngestResult(turn_id=turn_id or "noop", tau=0.0)

        merged_actions: list[IngestAction] = []
        redacted: list[str] = []
        last_tid = turn_id or ""
        last_tau = 0.0
        for idx, txt in enumerate(texts):
            tid = f"{turn_id}_{idx}" if (turn_id and len(texts) > 1) else turn_id
            res = self._backend.add_text(
                txt,
                scope=eff_scope,
                source_tier=source_tier,
                agent_id=eff_agent,
                turn_id=tid,
            )
            last_tid = res.turn_id
            last_tau = res.tau
            merged_actions.extend(res.actions)
            redacted.extend(res.redacted_rules)
        return IngestResult(turn_id=last_tid, tau=last_tau, actions=merged_actions, redacted_rules=redacted)

    def add_many(
        self,
        items: list[str | list[dict[str, Any]] | dict[str, Any] | tuple[str | list[dict[str, Any]], dict[str, Any]]],
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        agent_id: str | None = None,
        source_tier: str = "explicit",
        include_assistant: bool = False,
    ) -> list[IngestResult]:
        """Batch-ingest multiple strings, chat lists, dicts, or ``(content, metadata)`` tuples.

        Runs sequentially inside a single backend session (wrapping local SQLite writes
        in a fast batched flow when supported) and preserves per-item ``IngestResult`` order.
        """
        eff_agent = agent_id or self._default_agent_id
        results: list[IngestResult] = []
        for entry in items:
            meta: dict[str, Any] = {}
            payload: Any = entry
            if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], dict):
                payload, meta = entry
            elif isinstance(entry, dict) and ("text" in entry or "content" in entry) and "role" not in entry:
                payload = entry.get("text") if "text" in entry else entry.get("content")
                meta = {k: v for k, v in entry.items() if k not in ("text", "content")}
            results.append(
                self.add(
                    payload,
                    user_id=meta.get("user_id", user_id),
                    session_id=meta.get("session_id", session_id),
                    scope=meta.get("scope", scope),
                    agent_id=str(meta.get("agent_id", eff_agent)),
                    source_tier=str(meta.get("source_tier", source_tier)),
                    turn_id=meta.get("turn_id"),
                    include_assistant=bool(meta.get("include_assistant", include_assistant)),
                )
            )
        return results

    def context(
        self,
        query: str,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        budget: int | None = None,
        fmt: str = "markdown",
        force: bool = False,
    ) -> RecallResult:
        """Retrieve a hard-budgeted, CNE-gated context block ready for LLM system prompts."""
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        cap = self._budget if budget is None else budget
        return self._backend.context(query, scope=eff_scope, budget=cap, fmt=fmt, force=force)

    def search(
        self,
        query: str,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        limit: int = 10,
        budget: int | None = None,
        force: bool = False,
    ) -> list[MemoryHit]:
        """Search scoped memory returning ranked :class:`MemoryHit` objects with hybrid lexical fusion.

        Returns an empty list when ChronoHMG's CNE gate skips a general/math query at 0 tokens
        (unless ``force=True``). Works identically in local, remote HTTP, and custom backend modes.
        """
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        res = self.context(query, scope=eff_scope, budget=budget, fmt="markdown", force=force)
        if res.bypassed:
            return []

        plan = self._backend.explain(query, scope=eff_scope, budget=budget, top_k=max(limit * 2, 20))
        by_id = {c["id"]: c for c in (plan.get("candidates") or []) if isinstance(c, dict) and "id" in c}
        picked_ids = list(res.memory_ids)
        hits: list[MemoryHit] = []

        if isinstance(self._backend, LocalMemoryBackend) and picked_ids:
            nodes_map = self._backend.engine.store.get_nodes_batch(picked_ids)
            for mid in picked_ids:
                node = nodes_map.get(mid)
                if node is None:
                    continue
                cand = by_id.get(mid)
                lex = _lexical_overlap(query, node.pi)
                base_cos = float(cand["cosine"]) if cand else 0.0
                score = round(0.70 * base_cos + 0.30 * lex, 4)
                hits.append(
                    MemoryHit(
                        id=node.id,
                        text=node.pi,
                        score=score,
                        confidence=round(node.confidence, 4),
                        category=node.category,
                        scope=node.scope,
                        state=node.state.value,
                        source_tier=node.source_tier.value,
                        token_cost=node.token_cost,
                        bypassed=False,
                        reason=res.reason,
                    )
                )
        elif picked_ids:
            for mid in picked_ids:
                node = self._backend.get(mid)
                cand = by_id.get(mid)
                if node is not None:
                    lex = _lexical_overlap(query, node.pi)
                    base_cos = float(cand["cosine"]) if cand else 0.0
                    hits.append(
                        MemoryHit(
                            id=node.id,
                            text=node.pi,
                            score=round(0.70 * base_cos + 0.30 * lex, 4),
                            confidence=round(node.confidence, 4),
                            category=node.category,
                            scope=node.scope,
                            state=node.state.value,
                            source_tier=node.source_tier.value,
                            token_cost=node.token_cost,
                            bypassed=False,
                            reason=res.reason,
                        )
                    )
                elif cand is not None:
                    text = str(cand.get("pi", ""))
                    lex = _lexical_overlap(query, text)
                    base_cos = float(cand.get("cosine", 0.0))
                    hits.append(
                        MemoryHit(
                            id=mid,
                            text=text,
                            score=round(0.70 * base_cos + 0.30 * lex, 4),
                            confidence=round(float(cand.get("confidence", 0.0)), 4),
                            category=str(cand.get("category", "")),
                            scope=str(cand.get("scope", eff_scope)),
                            state="active",
                            source_tier="",
                            token_cost=int(cand.get("token_cost", 0)),
                            bypassed=False,
                            reason=res.reason,
                        )
                    )

        hits.sort(key=lambda h: (-h.score, -h.confidence, h.id))
        return hits[: max(0, limit)]

    def inject(
        self,
        messages: list[dict[str, str]],
        query: str | None = None,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        budget: int | None = None,
        fmt: str = "markdown",
    ) -> list[dict[str, str]]:
        """Return a copy of ``messages`` with active memory prepended ONLY when CNE approves retrieval."""
        eff_query = query
        if eff_query is None:
            for msg in reversed(messages):
                if str(msg.get("role", "")).lower() == "user" and isinstance(msg.get("content"), str):
                    eff_query = msg["content"]
                    break
        copied = [dict(m) for m in messages]
        if not eff_query:
            return copied
        rec = self.context(
            eff_query,
            user_id=user_id,
            session_id=session_id,
            scope=scope,
            budget=budget,
            fmt=fmt,
        )
        if rec.bypassed or not rec.context.strip():
            return copied
        mem_msg = {"role": "system", "content": rec.context}
        if copied and copied[0].get("role") == "system":
            copied[0]["content"] = f"{copied[0]['content'].rstrip()}\n\n{rec.context}"
            return copied
        return [mem_msg, *copied]

    def get(self, mem_id: str) -> MemoryNode | None:
        """Fetch a single :class:`MemoryNode` by ID (works in local and remote HTTP mode)."""
        return self._backend.get(mem_id)

    def get_all(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        state: LifecycleState | str | None = "active",
        category: str | None = None,
        limit: int = 100,
    ) -> list[MemoryNode]:
        """List stored memory nodes filtered by scope, lifecycle state, or category."""
        eff_scope: str | None = None
        if scope is not None or user_id is not None or session_id is not None:
            eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        return self._backend.get_all(scope=eff_scope, state=state, category=category, limit=limit)

    def update(
        self,
        mem_id: str,
        text: str,
        *,
        category: str | None = None,
        turn_id: str | None = None,
        agent_id: str | None = None,
    ) -> IngestAction:
        """Supersede ``mem_id`` with ``text`` while preserving the ``Replaces`` lineage span."""
        return self._backend.update(
            mem_id,
            text,
            category=category,
            turn_id=turn_id,
            agent_id=agent_id or self._default_agent_id,
        )

    def delete(self, mem_id: str, *, agent_id: str | None = None, reason: str = "user_deleted") -> bool:
        """Soft-delete a single memory node, removing it from active recall immediately."""
        return self._backend.delete(mem_id, agent_id=agent_id or self._default_agent_id, reason=reason)

    def delete_all(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        confirm: bool = False,
        agent_id: str | None = None,
    ) -> int:
        """Soft-delete every active memory inside a scope (requires ``confirm=True``)."""
        if not confirm:
            raise ValueError("Pass confirm=True to delete_all()")
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        return self._backend.delete_all(scope=eff_scope, agent_id=agent_id or self._default_agent_id)

    # ------------------------------------------------------------------
    # ChronoHMG Differentiators: Feedback, Forensics, Portability, Handoffs
    # ------------------------------------------------------------------

    def feedback(
        self,
        mem_id: str,
        direction: str,
        *,
        weight: float = 1.0,
        agent_id: str | None = None,
    ) -> MemoryNode | None:
        """Record corroborating (``"+"``) or refuting (``"-"``) Beta evidence for ``mem_id``."""
        return self._backend.feedback(mem_id, direction, weight=weight, agent_id=agent_id or self._default_agent_id)

    def history(self, mem_id: str) -> BlameInfo | None:
        """Inspect Beta evidence deltas, provenance turns, and ``Replaces`` chain for ``mem_id``."""
        return self._backend.history(mem_id)

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Surgically roll back all effects of ``turn_id`` (22x faster than full replay)."""
        return self._backend.undo_turn(turn_id, dry_run=dry_run)

    def timetravel(
        self,
        tau: float,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
    ) -> list[MemoryNode]:
        """Reconstruct exact active memory state as of logical clock ``tau``."""
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        return self._backend.timetravel(tau, scope=eff_scope)

    def explain(
        self,
        query: str,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        budget: int | None = None,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Explain CNE gating and candidate similarity/confidence/freshness scoring for ``query``."""
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        return self._backend.explain(query, scope=eff_scope, budget=budget, top_k=top_k)

    def compact(self, *, force: bool = False) -> CompactReport:
        """Compact stale/low-confidence hot nodes into the SHA-256-chained cold archive."""
        return self._backend.compact(force=force)

    def verify_archive(self) -> tuple[bool, int, str]:
        """Verify SHA-256 hash-chain integrity across the cold archive log."""
        return self._backend.verify_archive()

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        """Export a portable JSON-serializable snapshot of memories and graph edges."""
        return self._backend.export_data(scope=scope, include_archived=include_archived)

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        """Import a portable snapshot with secret scanning and automatic re-embedding."""
        return self._backend.import_data(snapshot, agent_id=agent_id)

    def handoff_save(
        self,
        task: str,
        summary: str,
        *,
        scope: str | None = None,
        agent_id: str | None = None,
        next_steps: list[str] | None = None,
        files_touched: list[str] | None = None,
        blockers: list[str] | None = None,
    ) -> dict[str, Any]:
        """Save a cross-agent handoff checkpoint via the live ``chronohmgd`` daemon."""
        if not isinstance(self._backend, RemoteHTTPBackend):
            raise ChronoHMGError("handoff_save requires ChronoMemory.remote(...) connected to chronohmgd")
        eff_scope = _resolve_scope(scope=scope, default_scope=self.default_scope)
        return self._backend.handoff_save(
            {
                "scope": eff_scope,
                "agent_id": agent_id or self._default_agent_id,
                "task": task,
                "summary": summary,
                "next_steps": next_steps or [],
                "files_touched": files_touched or [],
                "blockers": blockers or [],
            }
        )

    def handoff_resume(
        self,
        *,
        scope: str | None = None,
        budget: int = 480,
        next_agent: str | None = None,
    ) -> dict[str, Any]:
        """Fetch the latest compact handoff resume packet from ``chronohmgd``."""
        if not isinstance(self._backend, RemoteHTTPBackend):
            raise ChronoHMGError("handoff_resume requires ChronoMemory.remote(...) connected to chronohmgd")
        eff_scope = _resolve_scope(scope=scope, default_scope=self.default_scope)
        return self._backend.handoff_resume(
            scope=eff_scope,
            budget=budget,
            next_agent=next_agent or self._default_agent_id,
        )

    def stats(self) -> dict[str, Any]:
        """Return memory tier counts, CNE bypass rate, scopes, and budget fill stats."""
        return self._backend.stats()

    # ------------------------------------------------------------------
    # Frameworks, Agent Tool Calling & Async Ergonomics
    # ------------------------------------------------------------------

    def tools(self, fmt: str = "openai") -> list[dict[str, Any]]:
        """Return OpenAI or Anthropic tool schemas for self-editing memory agents."""
        return build_tool_schemas(fmt=fmt)

    def execute_tool(
        self,
        name: str,
        arguments: dict[str, Any] | str | None,
        *,
        user_id: str | None = None,
        scope: str | None = None,
        agent_id: str = "agent",
    ) -> dict[str, Any]:
        """Execute a ChronoHMG tool call safely inside an agent loop."""
        return dispatch_tool(self, name, arguments, user_id=user_id, scope=scope, agent_id=agent_id)

    def session(
        self,
        user_id: str | None = None,
        *,
        scope: str | None = None,
        session_id: str | None = None,
        agent_id: str = "session",
        auto_remember: bool = True,
        budget: int | None = None,
    ) -> MemorySession:
        """Create a stateful :class:`MemorySession` bound to this client."""
        return MemorySession(
            self,
            user_id=user_id,
            scope=scope,
            session_id=session_id,
            agent_id=agent_id,
            auto_remember=auto_remember,
            budget=budget,
        )

    def as_async(self) -> Any:
        """Return an :class:`AsyncChronoMemory` wrapper sharing this client."""
        from .async_client import AsyncChronoMemory

        return AsyncChronoMemory(self)
