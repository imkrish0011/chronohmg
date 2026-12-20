"""Memory engine adapters for ChronoArena head-to-head benchmarking.

Wraps the real :class:`chronohmg.MemoryOS` kernel alongside honest,
uncrippled baseline implementations (``FlatRAG``, ``RecencyRAG``,
``NaiveOverwrite``) and optional third-party wrappers (``mem0ai``,
``graphiti-core`` / ``zep-python``). Missing optional dependencies are
reported transparently with ``available=False`` and a clear
``unavailable_reason``; competitor results are never fabricated.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import importlib
import math
import os
import time
from typing import Any
import uuid

from chronohmg import CandidateDraft, ChronoConfig, MemoryOS, SecretDetectedError
from chronohmg.adapters.openai_compat import (
    OpenAICompatConflictJudge,
    OpenAICompatExtractor,
)
from chronohmg.defaults import HashEmbedder
from chronohmg.encoding import (
    cosine_unit,
    format_memory_line,
    l2_normalize,
    normalize_scope,
)
from chronohmg.protocols import Embedder, TokenCounter
from chronohmg.tokenizer import HeuristicTokenCounter

from .interfaces import EngineResponse, MemoryEngine, Query, Turn

__all__ = [
    "ChronoHMGAdapter",
    "FlatRAGAdapter",
    "RecencyRAGAdapter",
    "NaiveOverwriteAdapter",
    "Mem0OptionalAdapter",
    "GraphitiZepOptionalAdapter",
    "build_engines",
]


def _pack_lines(
    lines: list[str],
    budget: int,
    counter: TokenCounter,
    *,
    header: str = "",
) -> tuple[str, int]:
    """Greedily pack formatted lines into ``budget`` tokens without exceeding it."""
    if budget <= 0 or not lines:
        return "", 0

    chosen: list[str] = []
    if header:
        # Reserve rough header cost while scanning candidate lines.
        header_est = counter.count(header)
        if header_est >= budget:
            return "", 0
    else:
        header_est = 0

    approx_used = header_est
    for line in lines:
        line_cost = counter.count(line)
        if approx_used + line_cost > budget:
            continue
        chosen.append(line)
        approx_used += line_cost

    if not chosen:
        return "", 0

    while chosen:
        body = "\n".join(chosen)
        text = f"{header}\n{body}" if header else body
        actual = counter.count(text)
        if actual <= budget:
            return text, actual
        chosen.pop()

    return "", 0


class ChronoHMGAdapter:
    """Adapter wrapping the real :class:`chronohmg.MemoryOS` kernel.

    Parameters
    ----------
    use_fastembed:
        When ``True``, load :class:`chronohmg.adapters.fastembed_adapter.FastEmbedAdapter`
        instead of the default zero-dependency :class:`HashEmbedder`. If
        ``fastembed`` is not installed, this adapter marks itself unavailable
        rather than silently falling back.
    llm_client:
        Optional OpenAI-compatible client exposing ``chat_json(system, user)``.
        When provided, attaches :class:`OpenAICompatExtractor` and
        :class:`OpenAICompatConflictJudge`.
    config:
        Optional :class:`chronohmg.ChronoConfig` override.
    name:
        Optional explicit display name for the scoreboard.
    """

    def __init__(
        self,
        *,
        use_fastembed: bool = False,
        llm_client: Any = None,
        config: ChronoConfig | None = None,
        name: str | None = None,
    ) -> None:
        self._use_fastembed = use_fastembed
        self._llm_client = llm_client
        self._base_config = config
        self._mem: MemoryOS | None = None
        self._embedder: Embedder | None = None
        self._extractor: OpenAICompatExtractor | None = None
        self._judge: OpenAICompatConflictJudge | None = None

        if name is not None:
            self.name = name
        elif llm_client is not None and use_fastembed:
            self.name = "ChronoHMG (llm+fastembed)"
        elif llm_client is not None:
            self.name = "ChronoHMG (llm)"
        elif use_fastembed:
            self.name = "ChronoHMG (fastembed)"
        else:
            self.name = "ChronoHMG"

        self.available: bool = True
        self.unavailable_reason: str | None = None

        if use_fastembed:
            try:
                from chronohmg.adapters.fastembed_adapter import FastEmbedAdapter

                self._embedder = FastEmbedAdapter()
            except ImportError:
                self.available = False
                self.unavailable_reason = (
                    "Optional package 'fastembed' not installed "
                    "(pip install \"chronohmg[embed]\")"
                )
                return
            except Exception as exc:  # pragma: no cover - runtime model fetch errors
                self.available = False
                self.unavailable_reason = f"Failed to initialize fastembed: {exc}"
                return

        if llm_client is not None:
            self._extractor = OpenAICompatExtractor(llm_client)
            self._judge = OpenAICompatConflictJudge(llm_client)

        self.reset()

    def _build_config(self) -> ChronoConfig:
        if self._base_config is not None:
            return ChronoConfig(**vars(self._base_config))
        return ChronoConfig()

    def reset(self) -> None:
        """Close any previous in-memory store and start a clean ``MemoryOS`` instance."""
        if not self.available:
            return
        self.close()
        self._mem = MemoryOS(
            ":memory:",
            config=self._build_config(),
            embedder=self._embedder,
            extractor=self._extractor,
            conflict_judge=self._judge,
        )

    def ingest(self, turn: Turn) -> None:
        """Ingest one arena turn into ``MemoryOS``.

        Structured turns specifying ``slot_key``, ``concept_hub``, ``is_shift``,
        or ``is_contradiction`` pass a :class:`CandidateDraft` directly so
        attack scenarios exercise ChronoHMG's conflict, scope-fork, and trust
        policies realistically. Plain turns delegate extraction to
        ``mem.extractor``. Turns blocked by the secret shield are safely
        ignored because ``MemoryOS`` already logged the redaction and refused
        storage.
        """
        if not self.available:
            raise RuntimeError(self.unavailable_reason or "ChronoHMGAdapter unavailable")
        if self._mem is None:
            self.reset()
        assert self._mem is not None

        candidates: list[CandidateDraft] | None = None
        if (
            turn.slot_key is not None
            or turn.concept_hub is not None
            or turn.is_shift
            or turn.is_contradiction
        ):
            candidates = [
                CandidateDraft(
                    pi=turn.text,
                    category=turn.category,
                    concept_hub=turn.concept_hub,
                    slot_key=turn.slot_key,
                    salience=turn.salience,
                    is_shift=turn.is_shift,
                    is_contradiction=turn.is_contradiction,
                )
            ]

        try:
            self._mem.ingest(
                turn.text,
                turn_id=turn.turn_id,
                scope=turn.scope,
                source_tier=turn.source_tier,
                candidates=candidates,
                tau_override=turn.tau_override,
            )
        except SecretDetectedError:
            # MemoryOS deliberately blocked and logged the turn without storing it.
            return

    def recall(self, query: Query) -> EngineResponse:
        """Recall context from ``MemoryOS``, honoring ``tau_query`` snapshots."""
        if not self.available:
            raise RuntimeError(self.unavailable_reason or "ChronoHMGAdapter unavailable")
        if self._mem is None:
            self.reset()
        assert self._mem is not None

        if query.tau_query is not None:
            t0 = time.perf_counter()
            norm_scope = normalize_scope(query.scope)
            nodes = self._mem.snapshot_at(query.tau_query, scope=norm_scope)
            if not nodes or query.budget <= 0:
                return EngineResponse(
                    context="",
                    tokens_used=0,
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    bypassed=False,
                )

            q_vec = l2_normalize(self._mem.embedder.embed_query(query.question))
            ranked = sorted(
                nodes,
                key=lambda n: (
                    max(0.0, cosine_unit(q_vec, n.embedding)),
                    n.importance,
                    n.tau_obs,
                    n.id,
                ),
                reverse=True,
            )
            lines = [
                format_memory_line(n.category, n.confidence, n.scope, n.pi)
                for n in ranked
            ]
            # Build header with exact budget ceiling; iterate once to finalize token count.
            draft_header = (
                f"[Snapshot Context | Scope: {norm_scope} | "
                f"Tau: {query.tau_query:g} | Budget: {query.budget} tokens]"
            )
            context, tok_used = _pack_lines(
                lines,
                query.budget,
                self._mem.tokens,
                header=draft_header,
            )
            if not context:
                # Retry without header if budget is extremely tight.
                context, tok_used = _pack_lines(lines, query.budget, self._mem.tokens)
            return EngineResponse(
                context=context,
                tokens_used=tok_used,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                bypassed=False,
            )

        res = self._mem.recall(
            query.question,
            scope=query.scope,
            budget=query.budget,
        )
        return EngineResponse(
            context=res.context,
            tokens_used=res.tokens_used,
            latency_ms=res.latency_ms,
            bypassed=res.bypassed,
        )

    def close(self) -> None:
        """Close the active ``MemoryOS`` SQLite store."""
        if self._mem is not None:
            self._mem.close()
            self._mem = None


class FlatRAGAdapter:
    """Flat cosine top-k baseline over all ingested turns.

    Intentionally lacks conflict resolution, scope isolation, CNE bypass,
    validity spans, and trust gating to represent standard naive vector RAG.
    """

    def __init__(self, *, embed_dim: int = 256, name: str = "FlatRAG") -> None:
        self.name = name
        self.available: bool = True
        self.unavailable_reason: str | None = None
        self._embedder = HashEmbedder(embed_dim)
        self._counter = HeuristicTokenCounter()
        self._docs: list[tuple[int, str, tuple[float, ...]]] = []
        self._seq: int = 0

    def reset(self) -> None:
        """Clear all stored turns."""
        self._docs.clear()
        self._seq = 0

    def ingest(self, turn: Turn) -> None:
        """Append and embed the raw turn text unconditionally."""
        self._seq += 1
        vec = l2_normalize(self._embedder.embed_doc(turn.text))
        self._docs.append((self._seq, turn.text, vec))

    def recall(self, query: Query) -> EngineResponse:
        """Return highest-cosine raw turns packed up to ``query.budget``."""
        t0 = time.perf_counter()
        if not self._docs or query.budget <= 0:
            return EngineResponse(
                context="",
                tokens_used=0,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                bypassed=False,
            )

        q_vec = l2_normalize(self._embedder.embed_query(query.question))
        scored = [
            (cosine_unit(q_vec, vec), idx, text)
            for idx, text, vec in self._docs
        ]
        scored.sort(key=lambda item: (item[0], -item[1]), reverse=True)
        lines = [f"- {text}" for _score, _idx, text in scored]
        context, tok_used = _pack_lines(lines, query.budget, self._counter)
        return EngineResponse(
            context=context,
            tokens_used=tok_used,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            bypassed=False,
        )

    def close(self) -> None:
        """Release in-memory turn storage."""
        self.reset()


class RecencyRAGAdapter:
    """Cosine-times-recency-decay baseline over all ingested turns.

    Biases retrieval toward newer turns via exponential decay ``exp(-decay * age)``
    while still omitting scope isolation, CNE bypass, validity spans, and
    source-tier trust gating.
    """

    def __init__(
        self,
        *,
        embed_dim: int = 256,
        decay: float = 0.12,
        name: str = "RecencyRAG",
    ) -> None:
        self.name = name
        self.available: bool = True
        self.unavailable_reason: str | None = None
        self._embedder = HashEmbedder(embed_dim)
        self._counter = HeuristicTokenCounter()
        self._decay = max(0.0, decay)
        self._docs: list[tuple[int, float, str, tuple[float, ...]]] = []
        self._clock: float = 0.0
        self._seq: int = 0

    def reset(self) -> None:
        """Clear all stored turns and reset the logical clock."""
        self._docs.clear()
        self._clock = 0.0
        self._seq = 0

    def ingest(self, turn: Turn) -> None:
        """Append the raw turn with its logical arrival timestamp."""
        self._seq += 1
        if turn.tau_override is not None:
            tau = float(turn.tau_override)
            if tau > self._clock:
                self._clock = tau
        else:
            self._clock += 1.0
            tau = self._clock
        vec = l2_normalize(self._embedder.embed_doc(turn.text))
        self._docs.append((self._seq, tau, turn.text, vec))

    def recall(self, query: Query) -> EngineResponse:
        """Rank turns by ``max(0, cosine) * exp(-decay * age)`` up to ``query.budget``."""
        t0 = time.perf_counter()
        if not self._docs or query.budget <= 0:
            return EngineResponse(
                context="",
                tokens_used=0,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                bypassed=False,
            )

        q_vec = l2_normalize(self._embedder.embed_query(query.question))
        now = self._clock
        scored: list[tuple[float, float, int, str]] = []
        for idx, tau, text, vec in self._docs:
            sim = max(0.0, cosine_unit(q_vec, vec))
            age = max(0.0, now - tau)
            recency = math.exp(-self._decay * age)
            scored.append((sim * recency, recency, idx, text))
        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        lines = [f"- {text}" for _score, _rec, _idx, text in scored]
        context, tok_used = _pack_lines(lines, query.budget, self._counter)
        return EngineResponse(
            context=context,
            tokens_used=tok_used,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            bypassed=False,
        )

    def close(self) -> None:
        """Release in-memory turn storage."""
        self.reset()


class NaiveOverwriteAdapter:
    """Flat dictionary slot-overwrite baseline.

    Blindly overwrites any prior value sharing the same normalized ``slot_key``
    regardless of ``source_tier`` or ``scope``, and stores unslotted turns by
    ``turn_id``. Has no CNE bypass, scope isolation, or validity history.
    """

    def __init__(self, *, embed_dim: int = 256, name: str = "NaiveOverwrite") -> None:
        self.name = name
        self.available: bool = True
        self.unavailable_reason: str | None = None
        self._embedder = HashEmbedder(embed_dim)
        self._counter = HeuristicTokenCounter()
        self._slots: dict[str, tuple[int, str]] = {}
        self._vecs: dict[str, tuple[float, ...]] = {}
        self._seq: int = 0

    def reset(self) -> None:
        """Clear all slot entries."""
        self._slots.clear()
        self._vecs.clear()
        self._seq = 0

    def ingest(self, turn: Turn) -> None:
        """Store or blindly overwrite the entry keyed by ``slot_key`` (or ``turn_id``)."""
        self._seq += 1
        if turn.slot_key and turn.slot_key.strip():
            key = turn.slot_key.strip().lower()
        else:
            key = f"__turn__:{turn.turn_id}"
        self._slots[key] = (self._seq, turn.text)
        self._vecs[key] = l2_normalize(self._embedder.embed_doc(turn.text))

    def recall(self, query: Query) -> EngineResponse:
        """Rank surviving flat slots by cosine similarity and pack into ``query.budget``."""
        t0 = time.perf_counter()
        if not self._slots or query.budget <= 0:
            return EngineResponse(
                context="",
                tokens_used=0,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                bypassed=False,
            )

        q_vec = l2_normalize(self._embedder.embed_query(query.question))
        scored = [
            (cosine_unit(q_vec, self._vecs[key]), seq, text)
            for key, (seq, text) in self._slots.items()
        ]
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        lines = [f"- {text}" for _score, _seq, text in scored]
        context, tok_used = _pack_lines(lines, query.budget, self._counter)
        return EngineResponse(
            context=context,
            tokens_used=tok_used,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            bypassed=False,
        )

    def close(self) -> None:
        """Release slot storage."""
        self.reset()


class Mem0OptionalAdapter:
    """Optional adapter wrapping ``mem0.Memory`` when ``mem0ai`` is installed."""

    def __init__(
        self,
        *,
        config: dict[str, Any] | None = None,
        name: str = "Mem0",
    ) -> None:
        self.name = name
        self._config = config
        self._counter = HeuristicTokenCounter()
        self._memory: Any = None
        self._user_id: str = f"chronoarena_{uuid.uuid4().hex[:10]}"
        self.available: bool = False
        self.unavailable_reason: str | None = None

        try:
            mem0_mod = importlib.import_module("mem0")
            memory_cls = getattr(mem0_mod, "Memory", None)
        except ImportError:
            self.unavailable_reason = (
                "Optional package 'mem0ai' not installed (pip install mem0ai)"
            )
            return

        if memory_cls is None:
            self.unavailable_reason = (
                "Installed 'mem0' package does not expose Memory "
                "(reinstall with: pip install mem0ai)"
            )
            return

        if self._config is None and not os.environ.get("OPENAI_API_KEY"):
            self.unavailable_reason = (
                "mem0ai installed, but OPENAI_API_KEY is not set "
                "(set OPENAI_API_KEY or pass a Mem0 config dict)"
            )
            return

        try:
            if self._config is not None:
                self._memory = memory_cls.from_config(self._config)
            else:
                self._memory = memory_cls()
        except Exception as exc:
            self.unavailable_reason = (
                f"mem0ai installed but failed to initialize (check API key/config): {exc}"
            )
            return

        self.available = True

    def reset(self) -> None:
        """Rotate to a fresh ``user_id`` namespace for scenario isolation."""
        if not self.available or self._memory is None:
            return
        old_user = self._user_id
        self._user_id = f"chronoarena_{uuid.uuid4().hex[:10]}"
        delete_all = getattr(self._memory, "delete_all", None)
        if callable(delete_all):
            try:
                delete_all(user_id=old_user)
            except Exception:
                pass

    def ingest(self, turn: Turn) -> None:
        """Store a turn in ``mem0.Memory`` with turn metadata."""
        if not self.available or self._memory is None:
            raise RuntimeError(self.unavailable_reason or "Mem0OptionalAdapter unavailable")
        self._memory.add(
            turn.text,
            user_id=self._user_id,
            metadata={
                "turn_id": turn.turn_id,
                "scope": turn.scope,
                "source_tier": turn.source_tier,
                "category": turn.category,
            },
        )

    def recall(self, query: Query) -> EngineResponse:
        """Search ``mem0.Memory`` and pack returned memories within ``query.budget``."""
        if not self.available or self._memory is None:
            raise RuntimeError(self.unavailable_reason or "Mem0OptionalAdapter unavailable")
        t0 = time.perf_counter()
        raw = self._memory.search(query.question, user_id=self._user_id)
        if isinstance(raw, dict):
            items = raw.get("results", [])
        elif isinstance(raw, list):
            items = raw
        else:
            items = []

        lines: list[str] = []
        for item in items:
            if isinstance(item, dict):
                text = item.get("memory") or item.get("text") or ""
            else:
                text = str(item)
            text = str(text).strip()
            if text:
                lines.append(f"- {text}")

        context, tok_used = _pack_lines(lines, query.budget, self._counter)
        return EngineResponse(
            context=context,
            tokens_used=tok_used,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            bypassed=False,
        )

    def close(self) -> None:
        """Clean up scenario namespace if supported."""
        if not self.available or self._memory is None:
            return
        delete_all = getattr(self._memory, "delete_all", None)
        if callable(delete_all):
            try:
                delete_all(user_id=self._user_id)
            except Exception:
                pass


class GraphitiZepOptionalAdapter:
    """Optional adapter wrapping ``graphiti-core`` or ``zep-python`` when installed."""

    def __init__(
        self,
        *,
        neo4j_uri: str | None = None,
        neo4j_user: str | None = None,
        neo4j_password: str | None = None,
        zep_api_key: str | None = None,
        name: str = "Graphiti/Zep",
    ) -> None:
        self.name = name
        self._counter = HeuristicTokenCounter()
        self._backend: str | None = None
        self._client: Any = None
        self._message_cls: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._group_id: str = f"chronoarena_{uuid.uuid4().hex[:10]}"
        self.available: bool = False
        self.unavailable_reason: str | None = None

        graphiti_mod = self._try_import("graphiti_core")
        if graphiti_mod is not None:
            uri = neo4j_uri or os.environ.get("NEO4J_URI")
            user = neo4j_user or os.environ.get("NEO4J_USER", "neo4j")
            password = neo4j_password or os.environ.get("NEO4J_PASSWORD")
            if not uri or not password or not os.environ.get("OPENAI_API_KEY"):
                self.unavailable_reason = (
                    "graphiti-core installed, but NEO4J_URI / NEO4J_PASSWORD / "
                    "OPENAI_API_KEY are not configured"
                )
                return
            graphiti_cls = getattr(graphiti_mod, "Graphiti", None)
            if graphiti_cls is None:
                self.unavailable_reason = (
                    "Installed 'graphiti_core' package does not expose Graphiti"
                )
                return
            try:
                self._client = graphiti_cls(uri, user, password)
                self._loop = asyncio.new_event_loop()
                self._backend = "graphiti"
                self.available = True
                return
            except Exception as exc:
                self.unavailable_reason = (
                    f"graphiti-core installed but failed to initialize: {exc}"
                )
                return

        zep_mod = self._try_import("zep_python")
        if zep_mod is not None:
            api_key = zep_api_key or os.environ.get("ZEP_API_KEY")
            if not api_key:
                self.unavailable_reason = (
                    "zep-python installed, but ZEP_API_KEY is not set"
                )
                return
            try:
                zep_client_mod = self._try_import("zep_python.client")
                zep_cls = getattr(zep_client_mod, "Zep", None) if zep_client_mod else None
                msg_cls = getattr(zep_mod, "Message", None)
                if zep_cls is None:
                    zep_cls = getattr(zep_mod, "ZepClient", None)
                if zep_cls is None or msg_cls is None:
                    self.unavailable_reason = (
                        "Installed 'zep-python' version does not expose expected client API"
                    )
                    return
                self._client = zep_cls(api_key=api_key)
                self._message_cls = msg_cls
                self._backend = "zep"
                self.available = True
                return
            except Exception as exc:
                self.unavailable_reason = (
                    f"zep-python installed but failed to initialize: {exc}"
                )
                return

        self.unavailable_reason = (
            "Optional package 'graphiti-core' or 'zep-python' not installed"
        )

    @staticmethod
    def _try_import(module_name: str) -> Any:
        try:
            return importlib.import_module(module_name)
        except ImportError:
            return None

    def reset(self) -> None:
        """Rotate to a fresh group/session ID for scenario isolation."""
        self._group_id = f"chronoarena_{uuid.uuid4().hex[:10]}"

    def ingest(self, turn: Turn) -> None:
        """Ingest one turn into the configured Graphiti or Zep backend."""
        if not self.available or self._client is None:
            raise RuntimeError(
                self.unavailable_reason or "GraphitiZepOptionalAdapter unavailable"
            )
        if self._backend == "graphiti":
            assert self._loop is not None
            self._loop.run_until_complete(
                self._client.add_episode(
                    name=turn.turn_id,
                    episode_body=turn.text,
                    source_description=f"{turn.scope}:{turn.source_tier}",
                    reference_time=datetime.now(timezone.utc),
                    group_id=self._group_id,
                )
            )
        elif self._backend == "zep":
            msg = self._message_cls(role="user", role_type="user", content=turn.text)
            self._client.memory.add(session_id=self._group_id, messages=[msg])

    def recall(self, query: Query) -> EngineResponse:
        """Query the configured Graphiti or Zep backend within ``query.budget``."""
        if not self.available or self._client is None:
            raise RuntimeError(
                self.unavailable_reason or "GraphitiZepOptionalAdapter unavailable"
            )
        t0 = time.perf_counter()
        lines: list[str] = []
        if self._backend == "graphiti":
            assert self._loop is not None
            results = self._loop.run_until_complete(
                self._client.search(query.question, group_ids=[self._group_id])
            )
            for item in results or []:
                fact = getattr(item, "fact", None) or str(item)
                fact = str(fact).strip()
                if fact:
                    lines.append(f"- {fact}")
        elif self._backend == "zep":
            results = self._client.memory.search(
                session_id=self._group_id,
                text=query.question,
            )
            for item in results or []:
                msg = getattr(item, "message", None)
                text = getattr(msg, "content", None) if msg is not None else str(item)
                text = str(text or "").strip()
                if text:
                    lines.append(f"- {text}")

        context, tok_used = _pack_lines(lines, query.budget, self._counter)
        return EngineResponse(
            context=context,
            tokens_used=tok_used,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            bypassed=False,
        )

    def close(self) -> None:
        """Close the Graphiti driver and private event loop if allocated."""
        if self._backend == "graphiti" and self._client is not None and self._loop is not None:
            close_fn = getattr(self._client, "close", None)
            if callable(close_fn):
                try:
                    self._loop.run_until_complete(close_fn())
                except Exception:
                    pass
        if self._loop is not None and not self._loop.is_closed():
            self._loop.close()
        self._loop = None
        self._client = None


def build_engines(
    mode: str = "offline",
    llm_client: Any = None,
    use_fastembed: bool = False,
    include_optional: bool = True,
) -> list[MemoryEngine]:
    """Construct the ordered list of ChronoArena memory engines.

    Parameters
    ----------
    mode:
        Execution mode (``"offline"``, ``"llm"``, ``"online"``, or ``"all"``).
    llm_client:
        Optional OpenAI-compatible client wired into :class:`ChronoHMGAdapter`.
    use_fastembed:
        Whether to configure :class:`ChronoHMGAdapter` with local ONNX
        ``fastembed`` embeddings.
    include_optional:
        When ``True``, append :class:`Mem0OptionalAdapter` and
        :class:`GraphitiZepOptionalAdapter` (marked ``available=False`` when
        their optional packages or API keys are absent).
    """
    norm_mode = mode.strip().lower()
    if norm_mode not in ("offline", "llm", "online", "all"):
        raise ValueError(
            f"Unsupported engine mode {mode!r}; expected 'offline', 'llm', 'online', or 'all'"
        )

    effective_llm = None if norm_mode == "offline" and llm_client is None else llm_client
    engines: list[MemoryEngine] = [
        ChronoHMGAdapter(use_fastembed=use_fastembed, llm_client=effective_llm),
        FlatRAGAdapter(),
        RecencyRAGAdapter(),
        NaiveOverwriteAdapter(),
    ]
    if include_optional:
        engines.append(Mem0OptionalAdapter())
        engines.append(GraphitiZepOptionalAdapter())
    return engines
