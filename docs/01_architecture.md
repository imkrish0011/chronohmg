# 01. System Architecture

`chronohmg` is designed like a tiny embedded **Memory Operating System**: one cohesive kernel (`MemoryOS`) cleanly separates **storage**, **trust/confidence**, **conflict resolution**, **relevance retrieval**, and **token-budget packing**.

## 1. Layered Design

Dependencies strictly flow **downward** — pure computation modules never touch SQLite, files, or HTTP.

```mermaid
flowchart TD
    A["Callers: Python Apps · CLI · Future chronohmgd (MCP) · ChronoArena"] --> B["MemoryOS Facade (mos.py)"]
    B --> C["Pre-Ingest Secret Shield (redact.py)"]
    B --> D["Normalization, IDs & Vector Packing (encoding.py)"]
    B --> E["Conflict Matrix (conflicts.py)"]
    B --> F["Closed-Form Math Engine (math_ops.py)"]
    B --> G["Token Budget Counter (tokenizer.py)"]
    B -.->|"typing.Protocol"| H["Pluggable Defaults / Adapters\n(defaults.py · adapters/)"]
    B --> I["HMGStore (store.py)"]
    I --> J["SQLite WAL (brain.db · 6 Tables)"]
    I --> K["In-RAM _hot_vecs Cache"]
    I --> L["archive.jsonl (SHA-256 Hash Chain)"]
```

### Why This Layering Matters
- **Zero required dependencies:** Every module inside `src/chronohmg/` imports only the Python 3.10+ standard library.
- **Testability:** `math_ops.py`, `conflicts.py`, `encoding.py`, and `redact.py` are pure and deterministic — every theorem check runs in milliseconds with zero mocks.
- **Single transactional source of truth:** Nodes, edges, reversible evidence logs, Markov transitions, and audit events all live inside **one SQLite WAL transaction boundary**.

---

## 2. The Three-Tier Hierarchical Memory Graph (HMG)

| Layer | Node Type | ID Format | Role |
|------:|-----------|-----------|------|
| `L = 0` | Atomic memory leaf | `mem_<sha256[:12]>` | Individual durable propositions (`"Use Python for all backend code."`) with Beta evidence, validity span `[τ_start, τ_end]`, and `scope`/`slot_key` tags. |
| `L = 1` | Concept hub | `hub_<sha256[:10]>` | Scoped topic grouping (`location`, `architecture`, `security`, etc.). Tracks `archived_children` tombstones after cold compaction. |
| `L = 2` | Category root | `cat_<slug>` | One of 9 core categories (`Preference`, `Goal`, `Skill`, `Project`, `Constraint`, `Decision`, `Environment`, `Security`, `Personal`) or `custom:<slug>`. |

Every `L=0` node links upward to its `L=1` hub (`ParentOf`), and every `L=1` hub links to its `L=2` category root (`BelongsTo`), guaranteeing Axiom 5.4 structural grounding.

---

## 3. Write & Evolution Plane (`MemoryOS.ingest`)

```mermaid
flowchart LR
    T["Raw Turn Text"] --> S["1. scan_and_redact()\nBlock 11 / Mask 3 / Entropy"]
    S --> E["2. Extractor.extract()\nCandidateDraft[]"]
    E --> N["3. NFC Clean + Embed\nHashEmbedder or Adapter"]
    N --> C["4. Scope-Aware Table 10\nConflict Scan (_hot_vecs + slot)"]
    C --> B["5. Beta (α, β) + Importance I\nσ_state 5-State Transition"]
    B --> W["6. Atomic SQLite WAL\n+ evidence_log Delta"]
```

Key design choices:
- **Pre-admission trust tiers (`SourceTier`):**
  - `explicit` → `α=9, β=1` (`C=0.900`) — fast-tracks standing user rules to `ACTIVE`.
  - `confirmed` → `α=4, β=1` (`C=0.800`) — admitted `ACTIVE` if `I ≥ 0.75`.
  - `inferred` → `α=2, β=1` (`C=0.667`) — held safely in the `VALIDATED` Pending Update Buffer (`C < 0.70`).
  - `untrusted` → `α=1, β=2` (`C=0.333`) — quarantined and **blocked from issuing `TEMPORAL_SHIFT` replacements**.
- **In-RAM conflict scanning:** Semantic competitor scans read `self._hot_vecs` (active `L=0` vectors cached in memory) combined with indexed `slot_key` SQLite lookups — avoiding full-table `O(N²)` scans on every turn.

---

## 4. Read & Context-Packing Plane (`MemoryOS.recall`)

```mermaid
flowchart LR
    Q["Query + Scope + B"] --> G{"1. CNE Gate\nneeds_memory()"}
    G -->|"No (General)"| Z["Bypass: 0 Tokens"]
    G -->|"Yes"| S["2. Scope-Filtered Seed Scan\nover _hot_vecs (+ W_spec)"]
    S --> H["3. Bounded h-Hop BFS\nincident_edges_batch()"]
    H --> U["4. Batch Load + Utility\nget_nodes_batch() · R=Rel·I·C·Fresh"]
    U --> K["5. Chain-Aware + Submodular\n0/1 Knapsack (≤ B)"]
    K --> O["6. Markdown or Escaped XML\nHard Trim Guard (≤ B)"]
```

In **`v0.2.0`**, Step 3 and Step 4 use **chunked batch SQLite queries** (`incident_edges_batch()` and `get_nodes_batch()`), eliminating the N+1 per-candidate `SELECT` loop present in `v0.1.0`.

---

## 5. SQLite WAL Storage Schema (`store.py`)

| Table | Primary Key | Key Columns | Purpose |
|-------|-------------|-------------|---------|
| `meta` | `key` | `key`, `value` | Stores `schema_version`, monotonic `logical_clock`, `embed_model_id`, `embed_dim`, `last_cold_hash`, `cold_seq`. |
| `memories` | `id` | `pi`, `embedding BLOB`, `tau_obs/start/end/upd`, `layer`, `scope`, `slot_key`, `state`, `source_tier`, `alpha`, `beta`, `confidence`, `importance`, `freq_count`, `token_cost`, `t_create`, `provenance_json`, `derived_from_json`, `replaces_prev_id`, `prev_tau_end`, `archived_children` | All 3 tiers of graph vertices. Enforces `CHECK` constraints directly in SQLite (`alpha > 0`, `beta > 0`, `0 < C < 1`, `token_cost >= 1`, valid states/layers). |
| `edges` | `(src, dst, edge_type)` | `weight`, `last_tau`, `meta_json` | Directed typed links with `ON DELETE CASCADE` foreign keys and `0 <= weight <= 1` check. |
| `evidence_log` | `log_id` | `mem_id`, `turn_id`, `d_alpha`, `d_beta`, `d_freq`, `prev_tau_upd`, `prev_state`, `created_tau`, `created_iso` | Append-only reversible delta ledger powering exact `rollback_tainted()` and `blame()`. |
| `concept_transitions` | `(src_hub, dst_hub)` | `prob`, `last_tau` | Stochastic Markov transition matrix `P_trans` for `speculative_prefetch()`. |
| `events` | `ev_id` | `ts_iso`, `tau`, `kind`, `agent_id`, `scope`, `summary` | Bounded audit ring (`max_events_retained=10,000`); never stores raw secret values. |

### Indexes
- `idx_mem_active_scope(state, scope, layer, tau_end)`
- `idx_mem_slot(slot_key, scope, state)`
- `idx_mem_tcreate(t_create)`
- `idx_mem_compact(state, layer, tau_upd)`
- `idx_edges_dst(dst, edge_type)`
- `idx_evlog_turn(turn_id)` and `idx_evlog_mem(mem_id)`

---

## 6. Cold Archive (`archive.jsonl`) & Crash Safety

When `MemoryOS.compact()` evicts stale or archived `L=0` leaves, it follows a **two-phase crash-safe order**:
1. **Append & single `fsync()` FIRST** via `store.append_cold_batch()`. Each line contains `seq`, `prev_hash`, `archived_tau`, `reason`, `parent_hub_id`, the serialized node (without vector BLOB), `edges_dropped`, and `hash = SHA-256(prev_hash + "|" + canonical_json)`.
2. **Atomic SQLite transaction SECOND**: increments parent hub `archived_children` tombstones and deletes evicted `L=0` rows (cascading incident edges).

If the process crashes between Steps 1 and 2, no data is lost (the archive already holds the record). Calling `verify_archive()` recomputes every link from `GENESIS_HASH` (`"0" * 64`) and catches even a 1-byte modification or truncation.

---

## 7. Concurrency Model

- `HMGStore` opens SQLite with `PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 5000`, `PRAGMA foreign_keys = ON`, and `check_same_thread=False`.
- Both `MemoryOS` and `HMGStore` guard multi-step operations with re-entrant `threading.RLock()`.
- Nested `with store.transaction():` blocks collapse safely into the outermost commit/rollback scope.
- Verified with 6 concurrent reader/writer threads in `tests/test_concurrency_e2e.py`.
