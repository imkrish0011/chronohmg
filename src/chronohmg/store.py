"""SQLite WAL hot graph store + crash-safe SHA-256-chained JSONL cold archive (A_cold)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .encoding import pack_vector, unpack_vector
from .models import Edge, EdgeType, EmbedderMismatchError, EvidenceRecord, LifecycleState, MemoryNode, SourceTier

SCHEMA_VERSION = "1"
GENESIS_HASH = "0" * 64

_DDL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id                TEXT PRIMARY KEY,
    pi                TEXT NOT NULL,
    embedding         BLOB NOT NULL,
    tau_obs           REAL NOT NULL,
    obs_iso           TEXT NOT NULL,
    tau_start         REAL NOT NULL,
    tau_end           REAL,
    tau_upd           REAL NOT NULL,
    category          TEXT NOT NULL,
    layer             INTEGER NOT NULL CHECK(layer IN (0, 1, 2)),
    scope             TEXT NOT NULL DEFAULT 'global',
    slot_key          TEXT,
    state             TEXT NOT NULL CHECK(state IN ('candidate','validated','active','stale','archived')),
    source_tier       TEXT NOT NULL DEFAULT 'explicit',
    alpha             REAL NOT NULL CHECK(alpha > 0),
    beta              REAL NOT NULL CHECK(beta > 0),
    confidence        REAL NOT NULL CHECK(confidence > 0 AND confidence < 1),
    importance        REAL NOT NULL CHECK(importance > 0 AND importance < 1),
    freq_count        INTEGER NOT NULL DEFAULT 1,
    salience          REAL NOT NULL DEFAULT 0.5,
    token_cost        INTEGER NOT NULL CHECK(token_cost >= 1),
    t_create          TEXT NOT NULL,
    agent_id          TEXT NOT NULL DEFAULT 'local',
    provenance_json   TEXT NOT NULL,
    derived_from_json TEXT NOT NULL DEFAULT '[]',
    replaces_prev_id  TEXT,
    prev_tau_end      REAL,
    archived_children INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_mem_active_scope ON memories(state, scope, layer, tau_end);
CREATE INDEX IF NOT EXISTS idx_mem_slot         ON memories(slot_key, scope, state);
CREATE INDEX IF NOT EXISTS idx_mem_tcreate      ON memories(t_create);
CREATE INDEX IF NOT EXISTS idx_mem_compact      ON memories(state, layer, tau_upd);

CREATE TABLE IF NOT EXISTS edges (
    src       TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    dst       TEXT NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    edge_type TEXT NOT NULL,
    weight    REAL NOT NULL CHECK(weight >= 0.0 AND weight <= 1.0),
    last_tau  REAL NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (src, dst, edge_type)
);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst, edge_type);

CREATE TABLE IF NOT EXISTS evidence_log (
    log_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id       TEXT NOT NULL,
    turn_id      TEXT NOT NULL,
    d_alpha      REAL NOT NULL,
    d_beta       REAL NOT NULL,
    d_freq       INTEGER NOT NULL DEFAULT 0,
    prev_tau_upd REAL NOT NULL,
    prev_state   TEXT NOT NULL,
    created_tau  REAL NOT NULL,
    created_iso  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evlog_turn ON evidence_log(turn_id);
CREATE INDEX IF NOT EXISTS idx_evlog_mem  ON evidence_log(mem_id);

CREATE TABLE IF NOT EXISTS concept_transitions (
    src_hub  TEXT NOT NULL,
    dst_hub  TEXT NOT NULL,
    prob     REAL NOT NULL CHECK(prob >= 0.0 AND prob <= 1.0),
    last_tau REAL NOT NULL,
    PRIMARY KEY (src_hub, dst_hub)
);

CREATE TABLE IF NOT EXISTS events (
    ev_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_iso   TEXT NOT NULL,
    tau      REAL NOT NULL,
    kind     TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    scope    TEXT NOT NULL,
    summary  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daemon_counters (
    key   TEXT PRIMARY KEY,
    value REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS daemon_agents (
    agent_id        TEXT PRIMARY KEY,
    last_seen_ts    REAL NOT NULL,
    last_seen_iso   TEXT NOT NULL,
    last_op         TEXT NOT NULL,
    last_scope      TEXT NOT NULL,
    ingest_count    INTEGER NOT NULL DEFAULT 0,
    recall_count    INTEGER NOT NULL DEFAULT 0,
    handoff_saves   INTEGER NOT NULL DEFAULT 0,
    handoff_resumes INTEGER NOT NULL DEFAULT 0,
    feedback_count  INTEGER NOT NULL DEFAULT 0,
    replace_count   INTEGER NOT NULL DEFAULT 0,
    rollback_count  INTEGER NOT NULL DEFAULT 0,
    sync_count      INTEGER NOT NULL DEFAULT 0,
    compact_count   INTEGER NOT NULL DEFAULT 0,
    tokens_used     INTEGER NOT NULL DEFAULT 0,
    bypass_count    INTEGER NOT NULL DEFAULT 0,
    error_count     INTEGER NOT NULL DEFAULT 0,
    last_latency_ms REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS handoff_history (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    scope              TEXT NOT NULL,
    agent_id           TEXT NOT NULL,
    task               TEXT NOT NULL,
    summary            TEXT NOT NULL,
    next_steps_json    TEXT NOT NULL DEFAULT '[]',
    files_touched_json TEXT NOT NULL DEFAULT '[]',
    blockers_json      TEXT NOT NULL DEFAULT '[]',
    updated_iso        TEXT NOT NULL,
    logical_clock      REAL NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_ho_scope ON handoff_history(scope, id);

CREATE TABLE IF NOT EXISTS session_checkpoints (
    scope                TEXT PRIMARY KEY,
    agent_id             TEXT NOT NULL,
    session_id           TEXT NOT NULL DEFAULT '',
    event_name           TEXT NOT NULL DEFAULT '',
    reason               TEXT NOT NULL DEFAULT '',
    goal                 TEXT NOT NULL DEFAULT '',
    latest_requests_json TEXT NOT NULL DEFAULT '[]',
    constraints_json     TEXT NOT NULL DEFAULT '[]',
    decisions_json       TEXT NOT NULL DEFAULT '[]',
    files_edited_json    TEXT NOT NULL DEFAULT '[]',
    commands_json        TEXT NOT NULL DEFAULT '[]',
    errors_json          TEXT NOT NULL DEFAULT '[]',
    failing_tests_json   TEXT NOT NULL DEFAULT '[]',
    root_causes_json     TEXT NOT NULL DEFAULT '[]',
    next_steps_json      TEXT NOT NULL DEFAULT '[]',
    source_path          TEXT NOT NULL DEFAULT '',
    content_hash         TEXT NOT NULL DEFAULT '',
    updated_ts           REAL NOT NULL DEFAULT 0.0,
    updated_iso          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_cursors (
    source_key   TEXT PRIMARY KEY,
    byte_offset  INTEGER NOT NULL DEFAULT 0,
    mtime_ns     INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL DEFAULT '',
    updated_ts   REAL NOT NULL DEFAULT 0.0
);
"""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_node(row: sqlite3.Row) -> MemoryNode:
    return MemoryNode(
        id=row["id"],
        pi=row["pi"],
        tau_obs=row["tau_obs"],
        obs_iso=row["obs_iso"],
        tau_start=row["tau_start"],
        tau_end=row["tau_end"],
        tau_upd=row["tau_upd"],
        category=row["category"],
        layer=row["layer"],
        scope=row["scope"],
        slot_key=row["slot_key"],
        state=LifecycleState(row["state"]),
        source_tier=SourceTier(row["source_tier"]),
        alpha=row["alpha"],
        beta=row["beta"],
        confidence=row["confidence"],
        importance=row["importance"],
        freq_count=row["freq_count"],
        salience=row["salience"],
        token_cost=row["token_cost"],
        t_create=row["t_create"],
        agent_id=row["agent_id"],
        provenance=json.loads(row["provenance_json"]),
        derived_from=json.loads(row["derived_from_json"]),
        replaces_prev_id=row["replaces_prev_id"],
        prev_tau_end=row["prev_tau_end"],
        archived_children=row["archived_children"],
        embedding=unpack_vector(row["embedding"]),
    )


def _row_to_edge(row: sqlite3.Row) -> Edge:
    return Edge(
        src=row["src"],
        dst=row["dst"],
        edge_type=EdgeType(row["edge_type"]),
        weight=row["weight"],
        last_tau=row["last_tau"],
        meta=json.loads(row["meta_json"]),
    )


class HMGStore:
    """Thread-safe SQLite WAL graph store paired with append-only JSONL cold archive."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        cold_log: str | Path | None = None,
        *,
        vector_pack: str = "float32",
        embed_model_id: str = "hash:sha256-123gram:256",
        embed_dim: int = 256,
        max_events_retained: int = 10_000,
    ) -> None:
        self.db_path = str(db_path)
        self.is_memory = self.db_path == ":memory:"
        self.vector_pack = vector_pack
        self.max_events_retained = max_events_retained
        self._lock = threading.RLock()
        self._in_txn = False

        if not self.is_memory:
            p = Path(self.db_path).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            self.db_path = str(p)
            self.cold_log: Path | None = (
                Path(cold_log).expanduser() if cold_log is not None else p.with_suffix(".archive.jsonl")
            )
            self.cold_log.parent.mkdir(parents=True, exist_ok=True)
        else:
            self.cold_log = Path(cold_log).expanduser() if cold_log is not None else None
            if self.cold_log is not None:
                self.cold_log.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000;")
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA temp_store = MEMORY;")
        if not self.is_memory:
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA synchronous = NORMAL;")
        self._conn.executescript(_DDL)
        cp_cols = {
            str(r[1])
            for r in self._conn.execute("PRAGMA table_info(session_checkpoints)").fetchall()
        }
        if "root_causes_json" not in cp_cols:
            self._conn.execute("ALTER TABLE session_checkpoints ADD COLUMN root_causes_json TEXT NOT NULL DEFAULT '[]'")
        self._fts_enabled = False
        try:
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts "
                "USING fts5(id UNINDEXED, pi, scope UNINDEXED, tokenize='porter unicode61')"
            )
            self._fts_enabled = True
        except sqlite3.OperationalError:
            self._fts_enabled = False
        self._conn.commit()

        # Meta initialization & embedder mismatch safety gate
        self._ensure_meta("schema_version", SCHEMA_VERSION)
        self._ensure_meta("logical_clock", "0.0")
        self._ensure_meta("last_cold_hash", GENESIS_HASH)
        self._ensure_meta("cold_seq", "0")

        existing_model = self.get_meta("embed_model_id")
        if existing_model is None:
            self.set_meta("embed_model_id", embed_model_id)
            self.set_meta("embed_dim", str(embed_dim))
        elif existing_model != embed_model_id:
            raise EmbedderMismatchError(
                f"Database was embedded with '{existing_model}', but current embedder is "
                f"'{embed_model_id}'. Run reindex() or switch back to matching embedder."
            )

    def __repr__(self) -> str:
        return f"HMGStore(db_path={self.db_path!r}, vector_pack={self.vector_pack!r})"

    def close(self) -> None:
        """Checkpoint WAL (for on-disk DBs) and close the SQLite connection."""
        with self._lock:
            if not self.is_memory:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
                except sqlite3.Error:
                    pass
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Run nested or top-level statements inside one atomic SQLite transaction."""
        with self._lock:
            if self._in_txn:
                yield
                return
            self._in_txn = True
            try:
                yield
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                self._in_txn = False

    def _maybe_commit(self) -> None:
        if not self._in_txn:
            self._conn.commit()

    def _ensure_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)", (key, value))
            self._maybe_commit()

    def get_meta(self, key: str) -> str | None:
        """Fetch a string value from the ``meta`` key-value table, or ``None``."""
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else None

    def set_meta(self, key: str, value: str) -> None:
        """Insert or update a string key-value entry in the ``meta`` table."""
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._maybe_commit()

    def get_clock(self) -> float:
        """Return the current monotonic logical clock ``tau``."""
        return float(self.get_meta("logical_clock") or "0.0")

    def tick_clock(self, step: float = 1.0) -> float:
        """Advance logical clock ``tau`` by ``step`` and return the new value."""
        with self._lock:
            cur = self.get_clock()
            nxt = cur + step
            self.set_meta("logical_clock", f"{nxt:.6f}")
            return nxt

    # --- Node CRUD ---

    def upsert_node(self, node: MemoryNode) -> None:
        """Insert a new node or update mutable lifecycle/evidence fields on conflict."""
        blob = pack_vector(node.embedding, self.vector_pack)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO memories (
                    id, pi, embedding, tau_obs, obs_iso, tau_start, tau_end, tau_upd,
                    category, layer, scope, slot_key, state, source_tier,
                    alpha, beta, confidence, importance, freq_count, salience,
                    token_cost, t_create, agent_id, provenance_json, derived_from_json,
                    replaces_prev_id, prev_tau_end, archived_children
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    embedding=excluded.embedding,
                    tau_start=excluded.tau_start,
                    tau_end=excluded.tau_end,
                    tau_upd=excluded.tau_upd,
                    state=excluded.state,
                    alpha=excluded.alpha,
                    beta=excluded.beta,
                    confidence=excluded.confidence,
                    importance=excluded.importance,
                    freq_count=excluded.freq_count,
                    salience=excluded.salience,
                    provenance_json=excluded.provenance_json,
                    archived_children=excluded.archived_children
                """,
                (
                    node.id,
                    node.pi,
                    blob,
                    node.tau_obs,
                    node.obs_iso,
                    node.tau_start,
                    node.tau_end,
                    node.tau_upd,
                    node.category,
                    node.layer,
                    node.scope,
                    node.slot_key,
                    node.state.value,
                    node.source_tier.value,
                    node.alpha,
                    node.beta,
                    node.confidence,
                    node.importance,
                    node.freq_count,
                    node.salience,
                    node.token_cost,
                    node.t_create,
                    node.agent_id,
                    json.dumps(node.provenance),
                    json.dumps(node.derived_from),
                    node.replaces_prev_id,
                    node.prev_tau_end,
                    node.archived_children,
                ),
            )
            if self._fts_enabled:
                self._conn.execute("DELETE FROM memories_fts WHERE id = ?", (node.id,))
                if node.layer == 0 and node.state == LifecycleState.ACTIVE:
                    self._conn.execute(
                        "INSERT INTO memories_fts(id, pi, scope) VALUES (?, ?, ?)",
                        (node.id, node.pi, node.scope),
                    )
            self._maybe_commit()

    def get_node(self, mem_id: str) -> MemoryNode | None:
        """Fetch a single :class:`MemoryNode` by ID, or ``None`` if absent."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM memories WHERE id = ?", (mem_id,)).fetchone()
            return _row_to_node(row) if row else None

    def get_nodes_batch(self, mem_ids: Iterable[str]) -> dict[str, MemoryNode]:
        """Batch-fetch nodes in chunked ``IN (...)`` queries to avoid N+1 SQLite overhead."""
        ids = list(dict.fromkeys(mem_ids))
        if not ids:
            return {}
        out: dict[str, MemoryNode] = {}
        chunk_size = 900
        with self._lock:
            for start in range(0, len(ids), chunk_size):
                chunk = ids[start : start + chunk_size]
                ph = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"SELECT * FROM memories WHERE id IN ({ph})", tuple(chunk)
                ).fetchall()
                for r in rows:
                    out[r["id"]] = _row_to_node(r)
        return out

    def all_nodes(self, *, layer: int | None = None, state: LifecycleState | None = None) -> list[MemoryNode]:
        """List stored nodes optionally filtered by graph ``layer`` and lifecycle ``state``."""
        clauses: list[str] = []
        params: list[Any] = []
        if layer is not None:
            clauses.append("layer = ?")
            params.append(layer)
        if state is not None:
            clauses.append("state = ?")
            params.append(state.value)
        sql = "SELECT * FROM memories"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY tau_obs ASC, id ASC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [_row_to_node(r) for r in rows]

    def active_l0_nodes(self, tau_now: float) -> list[MemoryNode]:
        """Return all active L=0 leaf nodes whose validity interval covers ``tau_now``."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM memories
                WHERE state = 'active' AND layer = 0
                  AND tau_start <= ?
                  AND (tau_end IS NULL OR tau_end >= ?)
                ORDER BY id ASC
                """,
                (tau_now, tau_now),
            ).fetchall()
            return [_row_to_node(r) for r in rows]

    def candidate_matches_for_slot(self, slot_key: str) -> list[MemoryNode]:
        """Return non-archived L=0 nodes sharing ``slot_key`` ordered newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE slot_key = ? AND layer = 0 AND state != 'archived' ORDER BY tau_obs DESC",
                (slot_key,),
            ).fetchall()
            return [_row_to_node(r) for r in rows]

    def nodes_by_turn(self, turn_id: str) -> list[MemoryNode]:
        """Return all L=0 nodes created by ``turn_id`` (seed set for taint rollback)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE t_create = ? AND layer = 0", (turn_id,)
            ).fetchall()
            return [_row_to_node(r) for r in rows]

    def delete_nodes_cascade(self, mem_ids: set[str]) -> int:
        """Delete nodes by ID (foreign-key cascade removes incident edges). Returns count."""
        if not mem_ids:
            return 0
        ids = list(mem_ids)
        deleted = 0
        with self._lock:
            for start in range(0, len(ids), 900):
                chunk = ids[start : start + 900]
                placeholders = ",".join("?" for _ in chunk)
                cur = self._conn.execute(
                    f"DELETE FROM memories WHERE id IN ({placeholders})", tuple(chunk)
                )
                deleted += cur.rowcount
            self._maybe_commit()
            return deleted

    def increment_archived_children(self, hub_id: str, count: int = 1) -> None:
        """Increment the cold-archive tombstone counter on an L=1/L=2 parent hub."""
        with self._lock:
            self._conn.execute(
                "UPDATE memories SET archived_children = archived_children + ? WHERE id = ?",
                (count, hub_id),
            )
            self._maybe_commit()

    def update_embedding(self, mem_id: str, vec: list[float] | tuple[float, ...]) -> None:
        """Replace a node's packed vector BLOB (used by ``MemoryOS.reindex``)."""
        blob = pack_vector(vec, self.vector_pack)
        with self._lock:
            self._conn.execute("UPDATE memories SET embedding = ? WHERE id = ?", (blob, mem_id))
            self._maybe_commit()

    def list_scopes(self) -> dict[str, dict[str, int]]:
        """Summarize L=0 node counts grouped by scope and lifecycle state."""
        out: dict[str, dict[str, int]] = {}
        with self._lock:
            rows = self._conn.execute(
                "SELECT scope, state, COUNT(*) AS cnt FROM memories WHERE layer = 0 GROUP BY scope, state"
            ).fetchall()
            for r in rows:
                sc = out.setdefault(r["scope"], {"active": 0, "validated": 0, "stale": 0, "archived": 0})
                if r["state"] in sc:
                    sc[r["state"]] = int(r["cnt"])
        return out

    # --- Edges ---

    def upsert_edge(self, edge: Edge) -> None:
        """Insert or update a directed typed edge with weight clamped to ``[0, 1]``."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO edges(src, dst, edge_type, weight, last_tau, meta_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(src, dst, edge_type) DO UPDATE SET
                    weight=excluded.weight,
                    last_tau=excluded.last_tau,
                    meta_json=excluded.meta_json
                """,
                (
                    edge.src,
                    edge.dst,
                    edge.edge_type.value,
                    max(0.0, min(1.0, edge.weight)),
                    edge.last_tau,
                    json.dumps(edge.meta),
                ),
            )
            self._maybe_commit()

    def get_edge(self, src: str, dst: str, edge_type: EdgeType) -> Edge | None:
        """Fetch a specific directed edge triple, or ``None`` if absent."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM edges WHERE src = ? AND dst = ? AND edge_type = ?",
                (src, dst, edge_type.value),
            ).fetchone()
            return _row_to_edge(row) if row else None

    def incident_edges(self, node_id: str, *, edge_types: set[str] | None = None) -> list[Edge]:
        """Return all incoming and outgoing edges touching ``node_id``."""
        with self._lock:
            if edge_types:
                ph = ",".join("?" for _ in edge_types)
                rows = self._conn.execute(
                    f"SELECT * FROM edges WHERE (src = ? OR dst = ?) AND edge_type IN ({ph})",
                    (node_id, node_id, *edge_types),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM edges WHERE src = ? OR dst = ?", (node_id, node_id)
                ).fetchall()
            return [_row_to_edge(r) for r in rows]

    def incident_edges_batch(
        self,
        node_ids: Iterable[str],
        *,
        edge_types: set[str] | None = None,
    ) -> dict[str, list[Edge]]:
        """Batch-fetch incident edges for many frontier nodes in minimal SQLite queries."""
        ids = list(dict.fromkeys(node_ids))
        out: dict[str, list[Edge]] = {nid: [] for nid in ids}
        if not ids:
            return out
        id_set = set(ids)
        type_list = sorted(edge_types) if edge_types else None
        chunk_size = 400  # 400 * 2 + edge_types stays safely under SQLite's 999 bind limit
        with self._lock:
            for start in range(0, len(ids), chunk_size):
                chunk = ids[start : start + chunk_size]
                ph = ",".join("?" for _ in chunk)
                if type_list:
                    tph = ",".join("?" for _ in type_list)
                    rows = self._conn.execute(
                        f"SELECT * FROM edges WHERE (src IN ({ph}) OR dst IN ({ph})) AND edge_type IN ({tph})",
                        (*chunk, *chunk, *type_list),
                    ).fetchall()
                else:
                    rows = self._conn.execute(
                        f"SELECT * FROM edges WHERE src IN ({ph}) OR dst IN ({ph})",
                        (*chunk, *chunk),
                    ).fetchall()
                for r in rows:
                    edge = _row_to_edge(r)
                    if edge.src in id_set:
                        out[edge.src].append(edge)
                    if edge.dst in id_set and edge.dst != edge.src:
                        out[edge.dst].append(edge)
        return out

    def outgoing_edges(self, src: str, edge_type: EdgeType | None = None) -> list[Edge]:
        """Return outgoing edges from ``src``, optionally filtered by ``edge_type``."""
        with self._lock:
            if edge_type is not None:
                rows = self._conn.execute(
                    "SELECT * FROM edges WHERE src = ? AND edge_type = ?", (src, edge_type.value)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM edges WHERE src = ?", (src,)).fetchall()
            return [_row_to_edge(r) for r in rows]

    def incoming_edges(self, dst: str, edge_type: EdgeType | None = None) -> list[Edge]:
        """Return incoming edges pointing to ``dst``, optionally filtered by ``edge_type``."""
        with self._lock:
            if edge_type is not None:
                rows = self._conn.execute(
                    "SELECT * FROM edges WHERE dst = ? AND edge_type = ?", (dst, edge_type.value)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM edges WHERE dst = ?", (dst,)).fetchall()
            return [_row_to_edge(r) for r in rows]

    def all_edges(self) -> list[Edge]:
        """Return every edge currently stored in the hot graph."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM edges").fetchall()
            return [_row_to_edge(r) for r in rows]

    def node_degree(self, node_id: str) -> int:
        """Return total undirected degree (incoming + outgoing edge count) of ``node_id``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM edges WHERE src = ? OR dst = ?", (node_id, node_id)
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def max_degree(self) -> int:
        """Return maximum node degree across the graph (``0`` if empty)."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT MAX(deg) AS md FROM (
                    SELECT node_id, COUNT(*) AS deg FROM (
                        SELECT src AS node_id FROM edges
                        UNION ALL
                        SELECT dst AS node_id FROM edges
                    ) GROUP BY node_id
                )
                """
            ).fetchone()
            return int(row["md"]) if row and row["md"] is not None else 0

    def derived_children(self, parent_id: str) -> list[str]:
        """Forward causal derivation children (strictly excludes Replaces edges!)."""
        out: set[str] = set()
        with self._lock:
            rows = self._conn.execute(
                "SELECT dst FROM edges WHERE src = ? AND edge_type = ?",
                (parent_id, EdgeType.DERIVED_FROM.value),
            ).fetchall()
            for r in rows:
                out.add(r["dst"])
            # Also check derived_from_json defensively for any node referencing parent_id
            l0_rows = self._conn.execute(
                "SELECT id, derived_from_json FROM memories WHERE layer = 0 AND derived_from_json != '[]'"
            ).fetchall()
            for r in l0_rows:
                parents = json.loads(r["derived_from_json"])
                if parent_id in parents:
                    out.add(r["id"])
        return sorted(out)

    # --- Evidence Log ---

    def append_evidence_log(
        self,
        mem_id: str,
        turn_id: str,
        d_alpha: float,
        d_beta: float,
        d_freq: int,
        prev_tau_upd: float,
        prev_state: str,
        created_tau: float,
    ) -> None:
        """Append one reversible Beta/state delta row to ``evidence_log``."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO evidence_log
                (mem_id, turn_id, d_alpha, d_beta, d_freq, prev_tau_upd, prev_state, created_tau, created_iso)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (mem_id, turn_id, d_alpha, d_beta, d_freq, prev_tau_upd, prev_state, created_tau, _utc_now_iso()),
            )
            self._maybe_commit()

    def evidence_log_for_mem(self, mem_id: str) -> list[dict[str, Any]]:
        """Return chronological evidence delta records for ``mem_id``."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM evidence_log WHERE mem_id = ? ORDER BY log_id ASC", (mem_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def pop_evidence_for_turns(self, turn_ids: set[str]) -> list[EvidenceRecord]:
        """Atomically fetch (newest-first) and delete evidence deltas matching ``turn_ids``."""
        if not turn_ids:
            return []
        with self._lock:
            ph = ",".join("?" for _ in turn_ids)
            rows = self._conn.execute(
                f"SELECT * FROM evidence_log WHERE turn_id IN ({ph}) ORDER BY log_id DESC",
                tuple(turn_ids),
            ).fetchall()
            self._conn.execute(f"DELETE FROM evidence_log WHERE turn_id IN ({ph})", tuple(turn_ids))
            self._maybe_commit()
            return [
                EvidenceRecord(
                    log_id=r["log_id"],
                    mem_id=r["mem_id"],
                    turn_id=r["turn_id"],
                    d_alpha=r["d_alpha"],
                    d_beta=r["d_beta"],
                    d_freq=r["d_freq"],
                    prev_tau_upd=r["prev_tau_upd"],
                    prev_state=r["prev_state"],
                    created_tau=r["created_tau"],
                    created_iso=r["created_iso"],
                )
                for r in rows
            ]

    # --- Markov Concept Transitions ---

    def get_transition_row(self, src_hub: str) -> dict[str, float]:
        """Return the outgoing Markov transition probabilities from ``src_hub``."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT dst_hub, prob FROM concept_transitions WHERE src_hub = ?", (src_hub,)
            ).fetchall()
            return {r["dst_hub"]: float(r["prob"]) for r in rows}

    def set_transition_row(self, src_hub: str, probs: dict[str, float], tau_now: float) -> None:
        """Replace the Markov transition row for ``src_hub`` with normalized probabilities."""
        with self._lock:
            self._conn.execute("DELETE FROM concept_transitions WHERE src_hub = ?", (src_hub,))
            for dst_hub, prob in probs.items():
                self._conn.execute(
                    "INSERT INTO concept_transitions(src_hub, dst_hub, prob, last_tau) VALUES (?, ?, ?, ?)",
                    (src_hub, dst_hub, max(0.0, min(1.0, prob)), tau_now),
                )
            self._maybe_commit()

    # --- Events ---

    def log_event(self, tau: float, kind: str, agent_id: str, scope: str, summary: str) -> None:
        """Record a bounded audit event (capped at ``max_events_retained`` rows)."""
        clipped = summary.replace("\n", " ")[:96]
        with self._lock:
            self._conn.execute(
                "INSERT INTO events(ts_iso, tau, kind, agent_id, scope, summary) VALUES (?, ?, ?, ?, ?, ?)",
                (_utc_now_iso(), tau, kind, agent_id, scope, clipped),
            )
            if self.max_events_retained > 0:
                self._conn.execute(
                    "DELETE FROM events WHERE ev_id <= (SELECT MAX(ev_id) - ? FROM events)",
                    (self.max_events_retained,),
                )
            self._maybe_commit()

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent audit events in chronological order."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY ev_id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    # --- Daemon Telemetry & Handoff History Persistence (v0.6.0, additive) ---

    def load_daemon_counters(self) -> dict[str, float]:
        """Load persisted kernel/daemon counters from ``daemon_counters``."""
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM daemon_counters").fetchall()
            return {str(r["key"]): float(r["value"]) for r in rows}

    def save_daemon_counters(self, counters: dict[str, float | int]) -> None:
        """Persist kernel/daemon counters atomically into ``daemon_counters``."""
        if not counters:
            return
        with self._lock:
            self._conn.executemany(
                "INSERT INTO daemon_counters(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [(str(k), float(v)) for k, v in counters.items()],
            )
            self._maybe_commit()

    def load_daemon_agents(self) -> list[dict[str, Any]]:
        """Load persisted per-agent telemetry ordered by most recently seen first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM daemon_agents ORDER BY last_seen_ts DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_daemon_agent(self, agent: dict[str, Any]) -> None:
        """Insert or update one agent's persisted telemetry row."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO daemon_agents(
                    agent_id, last_seen_ts, last_seen_iso, last_op, last_scope,
                    ingest_count, recall_count, handoff_saves, handoff_resumes,
                    feedback_count, replace_count, rollback_count, sync_count,
                    compact_count, tokens_used, bypass_count, error_count, last_latency_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    last_seen_ts = excluded.last_seen_ts,
                    last_seen_iso = excluded.last_seen_iso,
                    last_op = excluded.last_op,
                    last_scope = excluded.last_scope,
                    ingest_count = excluded.ingest_count,
                    recall_count = excluded.recall_count,
                    handoff_saves = excluded.handoff_saves,
                    handoff_resumes = excluded.handoff_resumes,
                    feedback_count = excluded.feedback_count,
                    replace_count = excluded.replace_count,
                    rollback_count = excluded.rollback_count,
                    sync_count = excluded.sync_count,
                    compact_count = excluded.compact_count,
                    tokens_used = excluded.tokens_used,
                    bypass_count = excluded.bypass_count,
                    error_count = excluded.error_count,
                    last_latency_ms = excluded.last_latency_ms
                """,
                (
                    str(agent["agent_id"]),
                    float(agent.get("last_seen_ts", 0.0)),
                    str(agent.get("last_seen_iso", "")),
                    str(agent.get("last_op", "")),
                    str(agent.get("last_scope", "global")),
                    int(agent.get("ingest_count", 0)),
                    int(agent.get("recall_count", 0)),
                    int(agent.get("handoff_saves", 0)),
                    int(agent.get("handoff_resumes", 0)),
                    int(agent.get("feedback_count", 0)),
                    int(agent.get("replace_count", 0)),
                    int(agent.get("rollback_count", 0)),
                    int(agent.get("sync_count", 0)),
                    int(agent.get("compact_count", 0)),
                    int(agent.get("tokens_used", 0)),
                    int(agent.get("bypass_count", 0)),
                    int(agent.get("error_count", 0)),
                    float(agent.get("last_latency_ms", 0.0)),
                ),
            )
            self._maybe_commit()

    def append_handoff_history(self, record: dict[str, Any], *, max_rows: int = 200) -> None:
        """Append one secret-scanned handoff record to ``handoff_history`` with bounded retention."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO handoff_history(
                    scope, agent_id, task, summary, next_steps_json,
                    files_touched_json, blockers_json, updated_iso, logical_clock
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(record.get("scope", "global")),
                    str(record.get("agent_id", "cli")),
                    str(record.get("task", "")),
                    str(record.get("summary", "")),
                    json.dumps(list(record.get("next_steps") or []), ensure_ascii=False),
                    json.dumps(list(record.get("files_touched") or []), ensure_ascii=False),
                    json.dumps(list(record.get("blockers") or []), ensure_ascii=False),
                    str(record.get("updated_iso", _utc_now_iso())),
                    float(record.get("logical_clock", 0.0)),
                ),
            )
            if max_rows > 0:
                self._conn.execute(
                    "DELETE FROM handoff_history WHERE id NOT IN "
                    "(SELECT id FROM handoff_history ORDER BY id DESC LIMIT ?)",
                    (int(max_rows),),
                )
            self._maybe_commit()

    def list_handoff_history(self, limit: int = 30, *, scope: str | None = None) -> list[dict[str, Any]]:
        """Return recent handoff checkpoints ordered oldest-to-newest for timeline display."""
        cap = max(1, min(200, int(limit)))
        with self._lock:
            if scope:
                rows = self._conn.execute(
                    "SELECT * FROM handoff_history WHERE scope = ? ORDER BY id DESC LIMIT ?",
                    (scope, cap),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM handoff_history ORDER BY id DESC LIMIT ?",
                    (cap,),
                ).fetchall()
        out: list[dict[str, Any]] = []
        for r in reversed(rows):
            out.append(
                {
                    "id": int(r["id"]),
                    "scope": str(r["scope"]),
                    "agent_id": str(r["agent_id"]),
                    "task": str(r["task"]),
                    "summary": str(r["summary"]),
                    "next_steps": json.loads(r["next_steps_json"]),
                    "files_touched": json.loads(r["files_touched_json"]),
                    "blockers": json.loads(r["blockers_json"]),
                    "updated_iso": str(r["updated_iso"]),
                    "logical_clock": float(r["logical_clock"]),
                }
            )
        return out

    # --- Cold Archive (append-only SHA-256 hash chain) ---

    def append_cold_batch(
        self,
        items: list[tuple[MemoryNode, list[dict[str, Any]], str | None, str]],
        tau_now: float,
    ) -> int:
        """Write + single fsync for a batch of hash-chained JSONL cold records (crash-safe & fast)."""
        if not items:
            return 0
        prev_hash = self.get_meta("last_cold_hash") or GENESIS_HASH
        seq = int(self.get_meta("cold_seq") or "0")
        iso = _utc_now_iso()
        buf = bytearray()
        for node, dropped_edges, parent_hub_id, reason in items:
            seq += 1
            payload: dict[str, Any] = {
                "v": 1,
                "seq": seq,
                "prev_hash": prev_hash,
                "archived_tau": tau_now,
                "archived_iso": iso,
                "reason": reason,
                "parent_hub_id": parent_hub_id,
                "node": node.to_public_dict(include_embedding=False),
                "edges_dropped": dropped_edges,
            }
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256((prev_hash + "|" + canonical).encode("utf-8")).hexdigest()
            payload["hash"] = digest
            buf.extend((json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
            prev_hash = digest
        raw = bytes(buf)
        if self.cold_log is not None:
            with self.cold_log.open("ab") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
        self.set_meta("last_cold_hash", prev_hash)
        self.set_meta("cold_seq", str(seq))
        return len(raw)

    def append_cold_record(
        self,
        node: MemoryNode,
        dropped_edges: list[dict[str, Any]],
        parent_hub_id: str | None,
        tau_now: float,
        reason: str,
    ) -> int:
        """Write + fsync one hash-chained JSONL entry. Returns bytes written."""
        prev_hash = self.get_meta("last_cold_hash") or GENESIS_HASH
        seq = int(self.get_meta("cold_seq") or "0") + 1
        payload: dict[str, Any] = {
            "v": 1,
            "seq": seq,
            "prev_hash": prev_hash,
            "archived_tau": tau_now,
            "archived_iso": _utc_now_iso(),
            "reason": reason,
            "parent_hub_id": parent_hub_id,
            "node": node.to_public_dict(include_embedding=False),
            "edges_dropped": dropped_edges,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256((prev_hash + "|" + canonical).encode("utf-8")).hexdigest()
        payload["hash"] = digest
        line = json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
        raw = line.encode("utf-8")

        if self.cold_log is not None:
            with self.cold_log.open("ab") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
        self.set_meta("last_cold_hash", digest)
        self.set_meta("cold_seq", str(seq))
        return len(raw)

    def verify_cold_archive(self) -> tuple[bool, int, str]:
        """Recompute SHA-256 chain across archive.jsonl to detect tampering or truncation."""
        if self.cold_log is None or not self.cold_log.exists():
            return True, 0, "no cold archive yet"
        prev = GENESIS_HASH
        count = 0
        with self.cold_log.open("r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    return False, count, f"corrupt JSON at line {lineno}: {exc}"
                claimed_hash = rec.pop("hash", None)
                if rec.get("prev_hash") != prev:
                    return False, count, f"broken prev_hash link at line {lineno}"
                canonical = json.dumps(rec, sort_keys=True, separators=(",", ":"))
                expected = hashlib.sha256((prev + "|" + canonical).encode("utf-8")).hexdigest()
                if claimed_hash != expected:
                    return False, count, f"hash mismatch at line {lineno}"
                prev = claimed_hash
                count += 1
        return True, count, "ok"

    def counts_summary(self) -> dict[str, Any]:
        """Return live storage counts across states, layers, edges, evidence log, and cold archive."""
        with self._lock:
            by_state = {"candidate": 0, "validated": 0, "active": 0, "stale": 0, "archived": 0}
            rows = self._conn.execute(
                "SELECT state, COUNT(*) AS cnt FROM memories WHERE layer = 0 GROUP BY state"
            ).fetchall()
            for r in rows:
                by_state[r["state"]] = int(r["cnt"])
            hubs = int(
                self._conn.execute("SELECT COUNT(*) FROM memories WHERE layer > 0").fetchone()[0]
            )
            edges = int(self._conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
            evlog = int(self._conn.execute("SELECT COUNT(*) FROM evidence_log").fetchone()[0])
            cold = int(self.get_meta("cold_seq") or "0")
            return {
                "l0_by_state": by_state,
                "hot_l0_total": sum(by_state.values()),
                "hubs_l1_l2": hubs,
                "hot_total": sum(by_state.values()) + hubs,
                "edges": edges,
                "evidence_log_rows": evlog,
                "cold_archived": cold,
                "logical_clock": self.get_clock(),
                "embed_model_id": self.get_meta("embed_model_id"),
            }

    def fts_search(self, query: str, *, limit: int = 20) -> list[tuple[str, float]]:
        """Run optional SQLite FTS5 keyword search returning ``(mem_id, score_0_1)`` pairs."""
        if not self._fts_enabled:
            return []
        terms = [t for t in re.findall(r"[A-Za-z0-9_]+", query.lower()) if len(t) >= 2 and t not in {
            "the", "and", "for", "with", "what", "which", "where", "when", "how", "why",
            "are", "was", "were", "does", "did", "can", "use", "our", "your", "this", "that",
        }]
        if not terms:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in terms[:12])
        with self._lock:
            try:
                rows = self._conn.execute(
                    "SELECT id, bm25(memories_fts) AS rank FROM memories_fts WHERE memories_fts MATCH ? ORDER BY rank ASC LIMIT ?",
                    (fts_query, max(1, int(limit))),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        out: list[tuple[str, float]] = []
        for r in rows:
            raw_rank = float(r["rank"]) if r["rank"] is not None else 0.0
            # SQLite FTS5 bm25() returns smaller (more negative) numbers for stronger matches.
            score = 1.0 / (1.0 + max(0.0, raw_rank + 5.0)) if raw_rank < 0 else (1.0 / (1.0 + raw_rank))
            out.append((str(r["id"]), min(1.0, max(0.05, score))))
        return out

    def upsert_session_checkpoint(self, cp: dict[str, Any]) -> None:
        """Persist a session handoff checkpoint separately from long-term memory nodes."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO session_checkpoints(
                    scope, agent_id, session_id, event_name, reason, goal,
                    latest_requests_json, constraints_json, decisions_json,
                    files_edited_json, commands_json, errors_json, failing_tests_json,
                    root_causes_json, next_steps_json, source_path, content_hash, updated_ts, updated_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(scope) DO UPDATE SET
                    agent_id = excluded.agent_id,
                    session_id = excluded.session_id,
                    event_name = excluded.event_name,
                    reason = excluded.reason,
                    goal = excluded.goal,
                    latest_requests_json = excluded.latest_requests_json,
                    constraints_json = excluded.constraints_json,
                    decisions_json = excluded.decisions_json,
                    files_edited_json = excluded.files_edited_json,
                    commands_json = excluded.commands_json,
                    errors_json = excluded.errors_json,
                    failing_tests_json = excluded.failing_tests_json,
                    root_causes_json = excluded.root_causes_json,
                    next_steps_json = excluded.next_steps_json,
                    source_path = excluded.source_path,
                    content_hash = excluded.content_hash,
                    updated_ts = excluded.updated_ts,
                    updated_iso = excluded.updated_iso
                """,
                (
                    str(cp["scope"]),
                    str(cp.get("agent_id", "session")),
                    str(cp.get("session_id", "")),
                    str(cp.get("event_name", "")),
                    str(cp.get("reason", "")),
                    str(cp.get("goal", "")),
                    json.dumps(list(cp.get("latest_requests") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("constraints") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("decisions") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("files_edited") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("commands") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("errors") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("failing_tests") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("root_causes") or []), ensure_ascii=False),
                    json.dumps(list(cp.get("next_steps") or []), ensure_ascii=False),
                    str(cp.get("source_path", "")),
                    str(cp.get("content_hash", "")),
                    float(cp.get("updated_ts", 0.0)),
                    str(cp.get("updated_iso", _utc_now_iso())),
                ),
            )
            self._maybe_commit()

    def get_session_checkpoint(self, scope: str) -> dict[str, Any] | None:
        """Fetch the latest harvested session checkpoint for ``scope``, or ``None``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM session_checkpoints WHERE scope = ?",
                (scope,),
            ).fetchone()
        if row is None:
            return None
        row_keys = set(row.keys())
        root_causes_raw = row["root_causes_json"] if "root_causes_json" in row_keys else "[]"
        return {
            "scope": row["scope"],
            "agent_id": row["agent_id"],
            "session_id": row["session_id"],
            "event_name": row["event_name"],
            "reason": row["reason"],
            "goal": row["goal"],
            "latest_requests": json.loads(row["latest_requests_json"]),
            "constraints": json.loads(row["constraints_json"]),
            "decisions": json.loads(row["decisions_json"]),
            "files_edited": json.loads(row["files_edited_json"]),
            "commands": json.loads(row["commands_json"]),
            "errors": json.loads(row["errors_json"]),
            "failing_tests": json.loads(row["failing_tests_json"]),
            "root_causes": json.loads(root_causes_raw),
            "next_steps": json.loads(row["next_steps_json"]),
            "source_path": row["source_path"],
            "content_hash": row["content_hash"],
            "updated_ts": float(row["updated_ts"]),
            "updated_iso": row["updated_iso"],
        }

    def delete_session_checkpoint(self, scope: str) -> bool:
        """Delete the session checkpoint for ``scope`` and return ``True`` if a row was removed."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM session_checkpoints WHERE scope = ?", (scope,))
            self._maybe_commit()
            return cur.rowcount > 0

    def delete_session_cursors_for_scope(self, scope: str) -> int:
        """Delete all incremental transcript cursors recorded for ``scope``."""
        needle = f"|{scope}|"
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM session_cursors WHERE instr(source_key, ?) > 0",
                (needle,),
            )
            self._maybe_commit()
            return int(cur.rowcount or 0)

    def list_session_checkpoints(self) -> list[dict[str, Any]]:
        """List all harvested session checkpoints ordered newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT scope FROM session_checkpoints ORDER BY updated_ts DESC"
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            cp = self.get_session_checkpoint(str(r["scope"]))
            if cp is not None:
                out.append(cp)
        return out

    def get_session_cursor(self, source_key: str) -> dict[str, Any] | None:
        """Return the incremental transcript cursor record for ``source_key``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT byte_offset, mtime_ns, content_hash, updated_ts FROM session_cursors WHERE source_key = ?",
                (source_key,),
            ).fetchone()
        if row is None:
            return None
        return {
            "source_key": source_key,
            "byte_offset": int(row["byte_offset"]),
            "mtime_ns": int(row["mtime_ns"]),
            "content_hash": str(row["content_hash"]),
            "updated_ts": float(row["updated_ts"]),
        }

    def upsert_session_cursor(
        self,
        *,
        source_key: str,
        byte_offset: int,
        mtime_ns: int,
        content_hash: str,
    ) -> None:
        """Store an incremental transcript cursor to make repeated hooks idempotent and fast."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO session_cursors(source_key, byte_offset, mtime_ns, content_hash, updated_ts)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(source_key) DO UPDATE SET
                    byte_offset = excluded.byte_offset,
                    mtime_ns = excluded.mtime_ns,
                    content_hash = excluded.content_hash,
                    updated_ts = excluded.updated_ts
                """,
                (source_key, int(byte_offset), int(mtime_ns), str(content_hash), float(self.get_clock())),
            )
            self._maybe_commit()
