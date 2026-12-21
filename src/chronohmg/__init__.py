"""ChronoHMG — Zero-dependency Memory Operating System for adaptive long-term AI memory.

Primary entrypoint: :class:`MemoryOS`. Configure hyperparameters with
:class:`ChronoConfig` and swap embedders, extractors, gates, tokenizers, or
conflict judges via the structural interfaces in ``chronohmg.protocols``.
"""

from __future__ import annotations

import logging

from .async_client import AsyncChronoMemory
from .client import ChronoMemory, MemoryHit
from .config import ChronoConfig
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
from .protocols import CNEGate, ConflictJudge, Embedder, Extractor, TokenCounter
from .tools import MemorySession, build_tool_schemas, dispatch_tool

# Standard Python library convention: never emit unconfigured logs.
logging.getLogger("chronohmg").addHandler(logging.NullHandler())

__version__ = "0.5.0"

__all__ = [
    "__version__",
    "ChronoMemory",
    "AsyncChronoMemory",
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
