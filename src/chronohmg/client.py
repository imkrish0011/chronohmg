"""High-level Mem0-caliber Python SDK facade (``ChronoMemory``) powered by ChronoHMG.

Supports local embedded zero-dependency SQLite WAL mode, remote ``chronohmgd`` HTTP mode,
one-line Ollama/Gemini/Groq/OpenAI provider presets, multi-tenant ``user_id`` scoping,
chat-message ingestion, hybrid vector + exact-lexical reranking, portable export/import,
retrieval explain plans, and MemGPT/Letta-style self-editing tool calling.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from .adapters.openai_compat import (
    OpenAICompatClient,
    OpenAICompatConflictJudge,
    OpenAICompatEmbedder,
    OpenAICompatExtractor,
)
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
    SecretDetectedError,
)
from .mos import MemoryOS
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, TokenCounter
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


class _RemoteHTTPTransport:
    """Minimal stdlib HTTP client talking to a running ``chronohmgd`` server."""

    def __init__(self, base_url: str, *, token: str | None = None, agent_id: str = "sdk", timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.agent_id = agent_id
        self.timeout = timeout

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send an HTTP JSON request to the configured ``chronohmgd`` daemon."""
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
            raise ChronoHMGError(f"Daemon HTTP {exc.code}: {err.get('error', raw)}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ChronoHMGError(f"Failed to reach chronohmgd at {self.base_url}: {exc}") from exc


class ChronoMemory:
    """High-level, developer-friendly Python SDK for ChronoHMG memory systems.

    Combines Mem0-style ergonomics (``add``, ``search``, ``get_all``, ``update``, ``delete``,
    ``user_id`` scoping, chat message lists, provider presets) with ChronoHMG's core strengths:
    zero-token CNE bypass, Beta confidence evolution, scope isolation, SHA-256 cold archives,
    pre-ingest secret blocking, and surgical taint rollback.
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
        _remote: _RemoteHTTPTransport | None = None,
    ) -> None:
        self.default_scope = normalize_scope(default_scope)
        self._remote = _remote
        if _remote is None:
            self._os: MemoryOS | None = MemoryOS(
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
            self._budget = self._os.cfg.token_budget
        else:
            self._os = None
            self._budget = budget

    def __repr__(self) -> str:
        if self._remote is not None:
            return f"ChronoMemory(mode='remote', url={self._remote.base_url!r})"
        assert self._os is not None
        return f"ChronoMemory(mode='local', db_path={self._os.store.db_path!r}, budget={self._budget})"

    def close(self) -> None:
        """Close the underlying local SQLite WAL store (no-op in remote HTTP mode)."""
        if self._os is not None:
            self._os.close()

    def __enter__(self) -> ChronoMemory:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def engine(self) -> MemoryOS:
        """Return the underlying :class:`MemoryOS` kernel (local mode only)."""
        if self._os is None:
            raise ChronoHMGError("engine is only available in local mode, not remote HTTP mode")
        return self._os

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
        """Connect to a live ``chronohmgd`` daemon over HTTP with zero extra dependencies."""
        transport = _RemoteHTTPTransport(url, token=token, agent_id=agent_id, timeout=timeout)
        return cls(_remote=transport, default_scope=default_scope, budget=budget)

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
    # Core CRUD (Mem0-Style Ergonomics + ChronoHMG Safety)
    # ------------------------------------------------------------------

    def add(
        self,
        content: str | list[dict[str, Any]],
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        agent_id: str = "sdk",
        source_tier: str = "explicit",
        turn_id: str | None = None,
        include_assistant: bool = False,
    ) -> IngestResult:
        """Ingest a string or OpenAI-style chat message list into scoped memory.

        Args:
            content: Single text note or list of ``{"role": ..., "content": ...}`` messages.
            user_id: Optional user identifier mapped to isolated scope ``user:<user_id>``.
            session_id: Optional session identifier for finer namespace isolation.
            scope: Explicit scope override (e.g. ``"repo:billing"`` or ``"personal"``).
            agent_id: Caller identity stored for auditability.
            source_tier: Trust tier (``explicit``, ``confirmed``, ``inferred``, ``untrusted``).
            turn_id: Optional explicit turn ID enabling later :meth:`undo_turn` rollback.
            include_assistant: Also ingest ``assistant`` turns when passing a chat message list.

        Returns:
            Combined :class:`IngestResult` summarizing every promoted, staged, dropped, or blocked item.
        """
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        texts = _extract_chat_texts(content, include_assistant=include_assistant)
        if not texts:
            return IngestResult(turn_id=turn_id or "noop", tau=0.0)

        if self._remote is not None:
            combined_actions: list[IngestAction] = []
            last_turn = turn_id or ""
            last_tau = 0.0
            for idx, txt in enumerate(texts):
                tid = f"{turn_id}_{idx}" if (turn_id and len(texts) > 1) else turn_id
                resp = self._remote.request(
                    "POST",
                    "/v1/ingest",
                    {
                        "text": txt,
                        "scope": eff_scope,
                        "source_tier": source_tier,
                        "agent_id": agent_id,
                        "turn_id": tid,
                    },
                )
                last_turn = str(resp.get("turn_id", tid or ""))
                last_tau = float(resp.get("tau", last_tau))
                for a in resp.get("actions") or []:
                    combined_actions.append(IngestAction(**a))
            return IngestResult(turn_id=last_turn, tau=last_tau, actions=combined_actions)

        assert self._os is not None
        merged_actions: list[IngestAction] = []
        redacted: list[str] = []
        last_tid = turn_id or ""
        last_clock = self._os.store.get_clock()
        for idx, txt in enumerate(texts):
            tid = f"{turn_id}_{idx}" if (turn_id and len(texts) > 1) else turn_id
            res = self._os.ingest(
                txt,
                turn_id=tid,
                scope=eff_scope,
                agent_id=agent_id,
                source_tier=source_tier,
            )
            last_tid = res.turn_id
            last_clock = res.tau
            merged_actions.extend(res.actions)
            redacted.extend(res.redacted_rules)
        return IngestResult(turn_id=last_tid, tau=last_clock, actions=merged_actions, redacted_rules=redacted)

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
        if self._remote is not None:
            resp = self._remote.request(
                "POST",
                "/v1/recall",
                {
                    "query": query,
                    "scope": eff_scope,
                    "budget": cap,
                    "fmt": fmt,
                    "force_retrieve": force,
                },
            )
            return RecallResult(**resp)
        assert self._os is not None
        return self._os.recall(query, scope=eff_scope, budget=cap, fmt=fmt, force_retrieve=force)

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
        (unless ``force=True``).
        """
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        res = self.context(query, scope=eff_scope, budget=budget, fmt="markdown", force=force)
        if res.bypassed:
            return []
        if self._remote is not None:
            hits: list[MemoryHit] = []
            for line in res.context.splitlines():
                if line.startswith("- "):
                    hits.append(
                        MemoryHit(
                            id="",
                            text=line[2:].strip(),
                            score=round(_lexical_overlap(query, line), 4),
                            confidence=0.0,
                            category="",
                            scope=eff_scope,
                            state="active",
                            source_tier="",
                            bypassed=False,
                            reason=res.reason,
                        )
                    )
            return hits[: max(0, limit)]

        assert self._os is not None
        plan = self._os.explain_recall(query, scope=eff_scope, budget=budget, top_k=max(limit * 2, 20))
        by_id = {c["id"]: c for c in plan["candidates"]}
        picked_ids = list(res.memory_ids)
        nodes_map = self._os.store.get_nodes_batch(picked_ids) if picked_ids else {}
        hits = []
        for mid in picked_ids:
            node = nodes_map.get(mid)
            if node is None:
                continue
            cand = by_id.get(mid)
            lex = _lexical_overlap(query, node.pi)
            base_cos = cand["cosine"] if cand else 0.0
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
        """Return a copy of ``messages`` with active memory prepended ONLY when CNE approves retrieval.

        Leaves ``messages`` untouched on general/math queries (0 wasted prompt tokens).
        """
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
        """Fetch a single :class:`MemoryNode` by ID (local mode only)."""
        return self.engine.store.get_node(mem_id)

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
        return self.engine.list_nodes(scope=eff_scope, state=state, category=category, limit=limit)

    def update(
        self,
        mem_id: str,
        text: str,
        *,
        category: str | None = None,
        turn_id: str | None = None,
        agent_id: str = "sdk",
    ) -> IngestAction:
        """Supersede ``mem_id`` with ``text`` while preserving the ``Replaces`` lineage span."""
        if self._remote is not None:
            existing_scope = self.default_scope
            resp = self._remote.request(
                "POST",
                "/v1/replace",
                {
                    "slot_or_id": mem_id,
                    "new_text": text,
                    "scope": existing_scope,
                    "turn_id": turn_id,
                    "agent_id": agent_id,
                    "category": category or "Project",
                },
            )
            return IngestAction(**resp)
        assert self._os is not None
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
        """Soft-delete a single memory node, removing it from active recall immediately."""
        return self.engine.delete(mem_id, agent_id=agent_id, reason=reason)

    def delete_all(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        scope: str | None = None,
        confirm: bool = False,
        agent_id: str = "sdk",
    ) -> int:
        """Soft-delete every active memory inside a scope (requires ``confirm=True``)."""
        if not confirm:
            raise ValueError("Pass confirm=True to delete_all()")
        eff_scope = _resolve_scope(scope=scope, user_id=user_id, session_id=session_id, default_scope=self.default_scope)
        nodes = self.engine.list_nodes(scope=eff_scope, state=LifecycleState.ACTIVE, limit=100_000)
        removed = 0
        for node in nodes:
            if node.scope != eff_scope:
                continue
            if self.engine.delete(node.id, agent_id=agent_id, reason="delete_all"):
                removed += 1
        return removed

    # ------------------------------------------------------------------
    # ChronoHMG Differentiators: Feedback, Forensics, Portability, Handoffs
    # ------------------------------------------------------------------

    def feedback(
        self,
        mem_id: str,
        direction: str,
        *,
        weight: float = 1.0,
        agent_id: str = "sdk",
    ) -> MemoryNode | None:
        """Record corroborating (``"+"``) or refuting (``"-"``) Beta evidence for ``mem_id``."""
        if self._remote is not None:
            resp = self._remote.request(
                "POST",
                "/v1/feedback",
                {"mem_id": mem_id, "direction": direction, "weight": weight, "agent_id": agent_id},
            )
            if not resp or "id" not in resp:
                return None
            ev = resp.get("evidence") or {}
            val = resp.get("validity") or {}
            from .models import SourceTier

            return MemoryNode(
                id=str(resp["id"]),
                pi=str(resp.get("pi", "")),
                tau_obs=float(resp.get("tau_obs", 0.0)),
                obs_iso=str(resp.get("obs_iso", "")),
                tau_start=float(val.get("tau_start", 0.0)),
                tau_end=float(val["tau_end"]) if val.get("tau_end") is not None else None,
                tau_upd=float(resp.get("tau_upd", 0.0)),
                category=str(resp.get("category", "Project")),
                layer=int(resp.get("layer", 0)),
                scope=str(resp.get("scope", self.default_scope)),
                slot_key=resp.get("slot_key"),
                state=LifecycleState(str(resp.get("state", "active"))),
                source_tier=SourceTier(str(resp.get("source_tier", "explicit"))),
                alpha=float(ev.get("alpha", 1.0)),
                beta=float(ev.get("beta", 1.0)),
                confidence=float(resp.get("confidence", 0.5)),
                importance=float(resp.get("importance", 0.5)),
                freq_count=int(resp.get("freq_count", 1)),
                salience=float(resp.get("salience", 0.5)),
                token_cost=int(resp.get("token_cost", 1)),
                t_create=str(resp.get("t_create", "")),
                agent_id=str(resp.get("agent_id", agent_id)),
                provenance=list(resp.get("provenance") or []),
                derived_from=list(resp.get("derived_from") or []),
                replaces_prev_id=resp.get("replaces_prev_id"),
                prev_tau_end=resp.get("prev_tau_end"),
                archived_children=int(resp.get("archived_children", 0)),
            )
        assert self._os is not None
        return self._os.record_feedback(mem_id, direction, weight=weight, agent_id=agent_id)

    def history(self, mem_id: str) -> BlameInfo | None:
        """Inspect Beta evidence deltas, provenance turns, and ``Replaces`` chain for ``mem_id``."""
        if self._remote is not None:
            try:
                resp = self._remote.request("GET", f"/v1/blame/{urllib.parse.quote(mem_id, safe='')}")
            except ChronoHMGError:
                return None
            return BlameInfo(**resp)
        assert self._os is not None
        return self._os.blame(mem_id)

    def undo_turn(self, turn_id: str, *, dry_run: bool = False) -> RollbackReport:
        """Surgically roll back all effects of ``turn_id`` (22× faster than full replay)."""
        if self._remote is not None:
            resp = self._remote.request("POST", "/v1/rollback", {"turn_id": turn_id, "dry_run": dry_run})
            return RollbackReport(**resp)
        assert self._os is not None
        return self._os.rollback_tainted(turn_id, dry_run=dry_run)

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
        return self.engine.snapshot_at(tau, scope=eff_scope)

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
        return self.engine.explain_recall(query, scope=eff_scope, budget=budget, top_k=top_k)

    def compact(self, *, force: bool = False) -> CompactReport:
        """Compact stale/low-confidence hot nodes into the SHA-256-chained cold archive."""
        if self._remote is not None:
            resp = self._remote.request("POST", "/v1/compact", {"force": force})
            return CompactReport(**resp)
        assert self._os is not None
        return self._os.compact(force=force)

    def verify_archive(self) -> tuple[bool, int, str]:
        """Verify SHA-256 hash-chain integrity across the cold archive log."""
        if self._remote is not None:
            resp = self._remote.request("GET", "/v1/verify-archive")
            return bool(resp.get("ok")), int(resp.get("records", 0)), str(resp.get("message", ""))
        assert self._os is not None
        return self._os.verify_archive()

    def export_data(self, *, scope: str | None = None, include_archived: bool = False) -> dict[str, Any]:
        """Export a portable JSON-serializable snapshot of memories and graph edges."""
        return self.engine.export_snapshot(scope=scope, include_archived=include_archived)

    def import_data(self, snapshot: dict[str, Any], *, agent_id: str = "import") -> dict[str, int]:
        """Import a portable snapshot with secret scanning and automatic re-embedding."""
        return self.engine.import_snapshot(snapshot, agent_id=agent_id)

    def handoff_save(
        self,
        task: str,
        summary: str,
        *,
        scope: str | None = None,
        agent_id: str = "sdk",
        next_steps: list[str] | None = None,
        files_touched: list[str] | None = None,
        blockers: list[str] | None = None,
    ) -> dict[str, Any]:
        """Save a cross-agent handoff checkpoint via the live ``chronohmgd`` daemon."""
        if self._remote is None:
            raise ChronoHMGError("handoff_save requires ChronoMemory.remote(...) connected to chronohmgd")
        eff_scope = _resolve_scope(scope=scope, default_scope=self.default_scope)
        return self._remote.request(
            "POST",
            "/v1/handoff",
            {
                "scope": eff_scope,
                "agent_id": agent_id,
                "task": task,
                "summary": summary,
                "next_steps": next_steps or [],
                "files_touched": files_touched or [],
                "blockers": blockers or [],
            },
        )

    def handoff_resume(
        self,
        *,
        scope: str | None = None,
        budget: int = 480,
        next_agent: str = "sdk",
    ) -> dict[str, Any]:
        """Fetch the latest compact handoff resume packet from ``chronohmgd``."""
        if self._remote is None:
            raise ChronoHMGError("handoff_resume requires ChronoMemory.remote(...) connected to chronohmgd")
        eff_scope = _resolve_scope(scope=scope, default_scope=self.default_scope)
        qs = urllib.parse.urlencode({"scope": eff_scope, "budget": budget, "next_agent": next_agent})
        return self._remote.request("GET", f"/v1/handoff?{qs}")

    def stats(self) -> dict[str, Any]:
        """Return memory tier counts, CNE bypass rate, scopes, and budget fill stats."""
        if self._remote is not None:
            return self._remote.request("GET", "/v1/stats")
        assert self._os is not None
        return self._os.stats()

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
