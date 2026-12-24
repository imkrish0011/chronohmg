"""ChronoHMG — Zero-dependency Memory Operating System for adaptive long-term AI memory.

Primary entrypoints: :class:`ChronoMemory`, :class:`MemoryBuilder`, and :class:`MemoryOS`.
Configure hyperparameters with :class:`ChronoConfig`, plug in custom backends via
:class:`MemoryBackend`, and swap embedders, extractors, gates, tokenizers, or
conflict judges via ``chronohmg.protocols``.
"""

from __future__ import annotations

import logging

from .async_client import AsyncChronoMemory
from .backends import LocalMemoryBackend, RemoteHTTPBackend
from .builder import MemoryBuilder
from .client import ChronoMemory, MemoryHit
from .config import ChronoConfig
from .integrations import (
    LangChainMemoryAdapter,
    LlamaIndexMemoryAdapter,
    make_async_fastapi_dependency,
    make_fastapi_dependency,
    remember_turns,
)
from .models import (
    BlameInfo,
    CandidateDraft,
    ChronoHMGError,
    CompactReport,
    ConflictOutcome,
    Edge,
    EdgeType,
    EmbedderMismatchError,
    EvidenceRecord,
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
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, MemoryBackend, TokenCounter
from .tools import MemorySession, build_tool_schemas, dispatch_tool

# Standard Python library convention: never emit unconfigured logs.
logging.getLogger("chronohmg").addHandler(logging.NullHandler())

__version__ = "0.7.5"

__all__ = [
    "__version__",
    "ChronoMemory",
    "AsyncChronoMemory",
    "MemoryBuilder",
    "MemoryBackend",
    "LocalMemoryBackend",
    "RemoteHTTPBackend",
    "LangChainMemoryAdapter",
    "LlamaIndexMemoryAdapter",
    "make_fastapi_dependency",
    "make_async_fastapi_dependency",
    "remember_turns",
    "MemorySession",
    "MemoryHit",
    "build_tool_schemas",
    "dispatch_tool",
    "MemoryOS",
    "ChronoConfig",
    "MemoryNode",
    "Edge",
    "EdgeType",
    "EvidenceRecord",
    "LifecycleState",
    "SourceTier",
    "ConflictOutcome",
    "CandidateDraft",
    "IngestAction",
    "IngestResult",
    "RecallResult",
    "RollbackReport",
    "CompactReport",
    "BlameInfo",
    "ChronoHMGError",
    "SecretDetectedError",
    "EmbedderMismatchError",
    "Embedder",
    "Extractor",
    "CNEGate",
    "ConflictJudge",
    "TokenCounter",
]
