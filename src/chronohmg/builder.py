"""Fluent builder API (``MemoryBuilder``) for configuring ``ChronoMemory`` and ``AsyncChronoMemory``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .async_client import AsyncChronoMemory
from .client import ChronoMemory
from .config import ChronoConfig
from .encoding import normalize_scope
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, MemoryBackend, TokenCounter


class MemoryBuilder:
    """Ergonomic, chainable builder for constructing ChronoHMG memory clients.

    Example:
        >>> mem = (
        ...     MemoryBuilder()
        ...     .in_memory()
        ...     .budget(512)
        ...     .scope("repo:billing")
        ...     .strict_scope()
        ...     .build()
        ... )
    """

    def __init__(self) -> None:
        self._mode: str = "local"
        self._db_path: str | Path = ":memory:"
        self._cold_log: str | Path | None = None
        self._remote_url: str = "http://127.0.0.1:7437"
        self._remote_token: str | None = None
        self._remote_agent_id: str = "sdk"
        self._remote_timeout: float = 10.0
        self._budget: int = 640
        self._default_scope: str = "global"
        self._strict_scope: bool | None = None
        self._vector_pack: str | None = None
        self._enable_submodular: bool | None = None
        self._config: ChronoConfig | None = None
        self._embedder: Embedder | None = None
        self._extractor: Extractor | None = None
        self._cne: CNEGate | None = None
        self._token_counter: TokenCounter | None = None
        self._conflict_judge: ConflictJudge | None = None
        self._backend: MemoryBackend | None = None
        self._provider: tuple[str, dict[str, Any]] | None = None

    def local(self, path: str | Path = "~/.chronohmg/brain.db", *, cold_log: str | Path | None = None) -> MemoryBuilder:
        """Store memories in a local SQLite WAL file (and optional SHA-256 cold archive)."""
        self._mode = "local"
        self._db_path = path
        self._cold_log = cold_log
        self._backend = None
        self._provider = None
        return self

    def in_memory(self) -> MemoryBuilder:
        """Use a fast ephemeral in-memory SQLite store (ideal for tests and scripts)."""
        self._mode = "local"
        self._db_path = ":memory:"
        self._cold_log = None
        self._backend = None
        self._provider = None
        return self

    def remote(
        self,
        url: str = "http://127.0.0.1:7437",
        *,
        token: str | None = None,
        agent_id: str = "sdk",
        timeout: float = 10.0,
    ) -> MemoryBuilder:
        """Connect to a live ``chronohmgd`` daemon over HTTP."""
        self._mode = "remote"
        self._remote_url = url
        self._remote_token = token
        self._remote_agent_id = agent_id
        self._remote_timeout = timeout
        self._backend = None
        self._provider = None
        return self

    def backend(self, custom_backend: MemoryBackend) -> MemoryBuilder:
        """Plug in a custom :class:`chronohmg.protocols.MemoryBackend` implementation."""
        self._mode = "custom"
        self._backend = custom_backend
        self._provider = None
        return self

    def budget(self, tokens: int) -> MemoryBuilder:
        """Set the hard knapsack prompt-token budget ceiling ``B``."""
        if tokens < 0:
            raise ValueError("budget tokens must be >= 0")
        self._budget = int(tokens)
        return self

    def scope(self, default_scope: str) -> MemoryBuilder:
        """Set the default namespace scope (e.g. ``'repo:api'`` or ``'personal'``)."""
        self._default_scope = default_scope
        return self

    def strict_scope(self, enabled: bool = True) -> MemoryBuilder:
        """Enable or disable strict scope isolation (no cross-scope bleed)."""
        self._strict_scope = bool(enabled)
        return self

    def vector_pack(self, mode: str = "int8") -> MemoryBuilder:
        """Select compact embedding storage format (``'float32'`` or ``'int8'``)."""
        if mode not in ("float32", "int8"):
            raise ValueError("vector_pack mode must be 'float32' or 'int8'")
        self._vector_pack = mode
        return self

    def submodular(self, enabled: bool = True) -> MemoryBuilder:
        """Enable or disable submodular diversity penalization during knapsack packing."""
        self._enable_submodular = bool(enabled)
        return self

    def config(self, cfg: ChronoConfig) -> MemoryBuilder:
        """Attach a pre-constructed :class:`ChronoConfig` object."""
        self._config = cfg
        return self

    def embedder(self, emb: Embedder) -> MemoryBuilder:
        """Swap in a custom :class:`Embedder` component."""
        self._embedder = emb
        return self

    def extractor(self, ext: Extractor) -> MemoryBuilder:
        """Swap in a custom :class:`Extractor` component."""
        self._extractor = ext
        return self

    def cne(self, gate: CNEGate) -> MemoryBuilder:
        """Swap in a custom Context Necessity Estimator (:class:`CNEGate`)."""
        self._cne = gate
        return self

    def conflict_judge(self, judge: ConflictJudge) -> MemoryBuilder:
        """Swap in a custom semantic :class:`ConflictJudge`."""
        self._conflict_judge = judge
        return self

    def token_counter(self, counter: TokenCounter) -> MemoryBuilder:
        """Swap in a custom :class:`TokenCounter`."""
        self._token_counter = counter
        return self

    def ollama(
        self,
        model: str = "qwen2.5:3b",
        *,
        base_url: str = "http://127.0.0.1:11434/v1",
        embed_model: str | None = "nomic-embed-text",
        embed_dim: int = 768,
    ) -> MemoryBuilder:
        """Configure a local Ollama OpenAI-compatible provider preset."""
        self._mode = "local"
        self._provider = (
            "ollama",
            {"model": model, "base_url": base_url, "embed_model": embed_model, "embed_dim": embed_dim},
        )
        return self

    def gemini(self, api_key: str | None = None, model: str = "gemini-2.5-flash") -> MemoryBuilder:
        """Configure a Google Gemini OpenAI-compatible provider preset."""
        self._mode = "local"
        self._provider = ("gemini", {"api_key": api_key, "model": model})
        return self

    def groq(self, api_key: str | None = None, model: str = "llama-3.3-70b-versatile") -> MemoryBuilder:
        """Configure a Groq OpenAI-compatible provider preset."""
        self._mode = "local"
        self._provider = ("groq", {"api_key": api_key, "model": model})
        return self

    def openai(
        self,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        *,
        embed_model: str | None = "text-embedding-3-small",
        embed_dim: int = 1536,
    ) -> MemoryBuilder:
        """Configure an OpenAI provider preset."""
        self._mode = "local"
        self._provider = (
            "openai",
            {"api_key": api_key, "model": model, "embed_model": embed_model, "embed_dim": embed_dim},
        )
        return self

    def _effective_config(self) -> ChronoConfig:
        base = self._config or ChronoConfig(token_budget=self._budget)
        kwargs: dict[str, Any] = {**base.__dict__, "token_budget": self._budget}
        if self._strict_scope is not None:
            kwargs["strict_scope"] = self._strict_scope
        if self._vector_pack is not None:
            kwargs["vector_pack"] = self._vector_pack
        if self._enable_submodular is not None:
            kwargs["enable_submodular"] = self._enable_submodular
        valid_fields = set(ChronoConfig.__dataclass_fields__.keys())
        return ChronoConfig(**{k: v for k, v in kwargs.items() if k in valid_fields})

    def build(self) -> ChronoMemory:
        """Construct and return a configured :class:`ChronoMemory` instance."""
        if self._mode == "custom" and self._backend is not None:
            return ChronoMemory(
                budget=self._budget,
                default_scope=self._default_scope,
                backend=self._backend,
            )

        if self._mode == "remote":
            return ChronoMemory.remote(
                self._remote_url,
                token=self._remote_token,
                agent_id=self._remote_agent_id,
                default_scope=self._default_scope,
                budget=self._budget,
                timeout=self._remote_timeout,
            )

        cfg = self._effective_config()
        resolved_db: str | Path = self._db_path
        resolved_cold: str | Path | None = self._cold_log
        if str(resolved_db) != ":memory:":
            db_p = Path(resolved_db).expanduser()
            db_p.parent.mkdir(parents=True, exist_ok=True)
            resolved_db = db_p
            if resolved_cold is None:
                resolved_cold = (
                    db_p.with_name("archive.jsonl")
                    if db_p.name == "brain.db"
                    else db_p.with_name(f"{db_p.stem}.archive.jsonl")
                )

        if self._provider is not None:
            name, opts = self._provider
            if name == "ollama":
                client = ChronoMemory.from_ollama(db_path=resolved_db, budget=self._budget, **opts)
            elif name == "gemini":
                client = ChronoMemory.from_gemini(db_path=resolved_db, budget=self._budget, **opts)
            elif name == "groq":
                client = ChronoMemory.from_groq(db_path=resolved_db, budget=self._budget, **opts)
            else:
                client = ChronoMemory.from_openai(db_path=resolved_db, budget=self._budget, **opts)
            client.default_scope = normalize_scope(self._default_scope)
            return client

        return ChronoMemory(
            db_path=resolved_db,
            cold_log=resolved_cold,
            budget=self._budget,
            default_scope=self._default_scope,
            config=cfg,
            embedder=self._embedder,
            extractor=self._extractor,
            cne=self._cne,
            token_counter=self._token_counter,
            conflict_judge=self._conflict_judge,
        )

    def build_async(self) -> AsyncChronoMemory:
        """Construct and return a configured :class:`AsyncChronoMemory` facade."""
        return AsyncChronoMemory(self.build())
