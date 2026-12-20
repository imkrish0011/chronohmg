"""Core dataclasses and engine protocol for the ChronoArena benchmark harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class Turn:
    """A single conversational or event turn fed into a memory engine."""

    turn_id: str
    text: str
    scope: str = "personal"
    source_tier: str = "explicit"
    slot_key: str | None = None
    is_shift: bool = False
    is_contradiction: bool = False
    category: str = "Preference"
    concept_hub: str | None = None
    salience: float = 0.85
    tau_override: float | None = None


@dataclass
class Query:
    """An evaluation query issued after ingesting a scenario's turns."""

    query_id: str
    question: str
    expected_substrings: list[str]
    forbidden_substrings: list[str] = field(default_factory=list)
    scope: str = "personal"
    budget: int = 640
    category: str = "general"
    tau_query: float | None = None
    expect_bypass: bool = False


@dataclass
class EngineResponse:
    """Normalized retrieval output returned by any ``MemoryEngine`` adapter."""

    context: str
    tokens_used: int
    latency_ms: float
    bypassed: bool = False


@dataclass
class Scenario:
    """A complete benchmark scenario containing ordered turns and test queries."""

    scenario_id: str
    title: str
    source: str
    turns: list[Turn]
    queries: list[Query]
    description: str = ""


@runtime_checkable
class MemoryEngine(Protocol):
    """Unified adapter contract implemented by ChronoHMG and baseline engines."""

    name: str
    available: bool
    unavailable_reason: str | None

    def reset(self) -> None:
        """Clear all stored memories and reset state before a new scenario."""
        ...

    def ingest(self, turn: Turn) -> None:
        """Ingest a single scenario turn into the memory engine."""
        ...

    def recall(self, query: Query) -> EngineResponse:
        """Retrieve context answering ``query`` within ``query.budget`` tokens."""
        ...

    def close(self) -> None:
        """Release any open database connections, files, or client handles."""
        ...
