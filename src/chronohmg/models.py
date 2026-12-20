"""Domain data models, enums, and exceptions for ChronoHMG."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class LifecycleState(str, Enum):
    """Deadlock-free five-state lifecycle (Definition 4.4)."""

    CANDIDATE = "candidate"
    VALIDATED = "validated"
    ACTIVE = "active"
    STALE = "stale"
    ARCHIVED = "archived"


class SourceTier(str, Enum):
    """Pre-admission trust tier controlling initial Beta priors & Replace authority."""

    EXPLICIT = "explicit"      # Direct user rule (alpha=9, beta=1 -> 0.90)
    CONFIRMED = "confirmed"    # Repeated/corroborated (alpha=4, beta=1 -> 0.80)
    INFERRED = "inferred"      # Background guess (alpha=2, beta=1 -> 0.667 -> buffer)
    UNTRUSTED = "untrusted"    # Pasted web/PDF/email (alpha=1, beta=2 -> 0.333 -> quarantine)


class EdgeType(str, Enum):
    """Typed semantic edge taxonomy across 4 families (Table 4)."""

    PARENT_OF = "ParentOf"
    CHILD_OF = "ChildOf"
    BELONGS_TO = "BelongsTo"
    SUPPORTS = "Supports"
    CONTRADICTS = "Contradicts"
    REPLACES = "Replaces"
    SCOPED_FORK = "ScopedFork"
    DERIVED_FROM = "DerivedFrom"
    PROJECT = "Project"
    TEMPORAL_VERSION = "TemporalVersion"
    SIMILAR_TO = "SimilarTo"


class ConflictOutcome(str, Enum):
    """Total exhaustive outcomes of Table 10 scope-aware conflict matrix."""

    COEXIST = "coexist"
    CORROBORATE = "corroborate"
    CONTRADICTION = "contradiction"
    TEMPORAL_SHIFT = "temporal_shift"
    SCOPED_FORK = "scoped_fork"


CORE_CATEGORIES = (
    "Preference",
    "Goal",
    "Skill",
    "Project",
    "Constraint",
    "Decision",
    "Environment",
    "Security",
    "Personal",
)


class ChronoHMGError(Exception):
    """Base library error."""


class SecretDetectedError(ChronoHMGError):
    """Raised when pre-ingest secret scanning blocks a turn (stores only rule names)."""

    def __init__(self, rules: list[str]) -> None:
        self.rules = rules
        super().__init__(f"Secret pattern blocked before ingest: {', '.join(rules)}")


class EmbedderMismatchError(ChronoHMGError):
    """Raised when DB embed_model_id does not match the configured Embedder."""


@dataclass
class MemoryNode:
    """Canonical 10-tuple memory object + v2 scope and causal lineage fields."""

    id: str
    pi: str
    tau_obs: float
    obs_iso: str
    tau_start: float
    tau_end: float | None
    tau_upd: float
    category: str
    layer: int
    scope: str
    slot_key: str | None
    state: LifecycleState
    source_tier: SourceTier
    alpha: float
    beta: float
    confidence: float
    importance: float
    freq_count: int
    salience: float
    token_cost: int
    t_create: str
    agent_id: str
    provenance: list[str] = field(default_factory=list)
    derived_from: list[str] = field(default_factory=list)
    replaces_prev_id: str | None = None
    prev_tau_end: float | None = None
    archived_children: int = 0
    embedding: tuple[float, ...] = ()

    def is_valid_at(self, tau_now: float) -> bool:
        """Return ``True`` if ``tau_now`` falls inside ``[tau_start, tau_end]``."""
        if tau_now < self.tau_start:
            return False
        if self.tau_end is not None and tau_now > self.tau_end:
            return False
        return True

    def is_eligible_for_k(self, tau_now: float, theta_c: float) -> bool:
        """Return ``True`` if this node is active, valid at ``tau_now``, and ``C >= theta_c``."""
        return (
            self.state == LifecycleState.ACTIVE
            and self.confidence >= theta_c
            and self.is_valid_at(tau_now)
        )

    def to_public_dict(self, include_embedding: bool = False) -> dict[str, Any]:
        """Serialize node fields into a JSON-safe dictionary (omitting vectors by default)."""
        d: dict[str, Any] = {
            "id": self.id,
            "pi": self.pi,
            "tau_obs": self.tau_obs,
            "obs_iso": self.obs_iso,
            "validity": {"tau_start": self.tau_start, "tau_end": self.tau_end},
            "tau_upd": self.tau_upd,
            "category": self.category,
            "layer": self.layer,
            "scope": self.scope,
            "slot_key": self.slot_key,
            "state": self.state.value,
            "source_tier": self.source_tier.value,
            "evidence": {"alpha": self.alpha, "beta": self.beta},
            "confidence": round(self.confidence, 6),
            "importance": round(self.importance, 6),
            "freq_count": self.freq_count,
            "token_cost": self.token_cost,
            "t_create": self.t_create,
            "agent_id": self.agent_id,
            "provenance": list(self.provenance),
            "derived_from": list(self.derived_from),
            "replaces_prev_id": self.replaces_prev_id,
            "prev_tau_end": self.prev_tau_end,
            "archived_children": self.archived_children,
        }
        if include_embedding:
            d["embedding"] = list(self.embedding)
        return d


@dataclass
class Edge:
    """Directed, typed, weighted edge e_ij = <m_i, m_j, psi_ij, w_ij>."""

    src: str
    dst: str
    edge_type: EdgeType
    weight: float
    last_tau: float
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class EvidenceRecord:
    """Append-only reversible evidence delta row."""

    log_id: int | None
    mem_id: str
    turn_id: str
    d_alpha: float
    d_beta: float
    d_freq: int
    prev_tau_upd: float
    prev_state: str
    created_tau: float
    created_iso: str


@dataclass
class CandidateDraft:
    """Output unit produced by an Extractor (Algorithm 1)."""

    pi: str
    category: str = "Preference"
    concept_hub: str | None = None
    slot_key: str | None = None
    salience: float = 0.65
    is_shift: bool = False
    is_contradiction: bool = False
    tau_end: float | None = None
    extra_weight: float | None = None
    replaces_hint: str | None = None
    derived_from: list[str] = field(default_factory=list)


@dataclass
class IngestAction:
    """Outcome record for a single extracted candidate processed during :meth:`MemoryOS.ingest`."""

    status: str  # dropped|staged|activated|corroborated|contradicted|replaced|forked|redacted
    mem_id: str | None
    pi: str
    scope: str
    reason: str = ""
    confidence: float | None = None
    importance: float | None = None
    replaced_id: str | None = None


@dataclass
class IngestResult:
    """Summary returned by :meth:`MemoryOS.ingest` for one conversation turn."""

    turn_id: str
    tau: float
    actions: list[IngestAction] = field(default_factory=list)
    redacted_rules: list[str] = field(default_factory=list)


@dataclass
class RecallResult:
    """Budgeted context payload and retrieval telemetry returned by :meth:`MemoryOS.recall`."""

    query: str
    scope: str
    context: str
    bypassed: bool
    tokens_used: int
    budget: int
    memory_ids: list[str] = field(default_factory=list)
    edges_used: list[tuple[str, str, str, float]] = field(default_factory=list)
    prefetched_hits: list[str] = field(default_factory=list)
    utility_total: float = 0.0
    candidates_visited: int = 0
    latency_ms: float = 0.0
    reason: str = ""


@dataclass
class RollbackReport:
    """Report of purged vertices, restored predecessors, and reversed deltas from rollback."""

    turn_id: str
    purged: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    bad_turns: list[str] = field(default_factory=list)
    deltas_reversed: int = 0
    dry_run: bool = False
    latency_ms: float = 0.0


@dataclass
class CompactReport:
    """Summary counts and bytes appended returned by :meth:`MemoryOS.compact`."""

    evicted: int = 0
    remaining_hot: int = 0
    cold_total: int = 0
    bytes_appended: int = 0


@dataclass
class BlameInfo:
    """Full forensic provenance report returned by :meth:`MemoryOS.blame`."""

    node: dict[str, Any]
    evidence_log: list[dict[str, Any]]
    replaces_chain: list[dict[str, Any]]
    derived_children: list[str]
    scoped_forks: list[str]
