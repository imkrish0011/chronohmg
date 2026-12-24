# 03. Complete API Reference

Every core kernel class, method, parameter, default, enum, exception, and protocol in **`chronohmg` v0.7.5** is documented below (see [09. Python SDK](09_python_sdk.md) and [07. Daemon & MCP](07_daemon_and_mcp.md) for SDK and daemon APIs).

---

## 1. `MemoryOS` (`chronohmg.MemoryOS`)

### Constructor & Lifecycle

```python
MemoryOS(
    db_path: str | Path = ":memory:",
    cold_log: str | Path | None = None,
    *,
    budget: int | None = None,
    config: ChronoConfig | None = None,
    embedder: Embedder | None = None,
    extractor: Extractor | None = None,
    cne: CNEGate | None = None,
    token_counter: TokenCounter | None = None,
    conflict_judge: ConflictJudge | None = None,
)
```

- Supports context manager protocol (`with MemoryOS(...) as mem:`).
- **`db_path`**: `":memory:"` or SQLite file path (auto-creates parent dirs; enables WAL).
- **`cold_log`**: Optional JSONL cold archive path (for on-disk DBs, defaults to `<db_path>.archive.jsonl`).
- **`budget`**: Convenience override for `config.token_budget`.
- Raises `EmbedderMismatchError` if reopening an existing DB with a different `embedder.model_id` (use `reindex()` to migrate).
- `close() -> None`: Checkpoints WAL (on-disk) and closes SQLite connection.

### Write & Evolution Methods

| Method | Signature | Returns | Notes |
|--------|-----------|---------|-------|
| `ingest` | `ingest(text, turn_id=None, *, scope="global", agent_id="local", source_tier=SourceTier.EXPLICIT, candidates=None, hint_slot=None, tau_override=None)` | `IngestResult` | Runs secret shield → extraction → NFC/embed → Table 10 conflict resolution → Beta update → atomic SQLite write. Raises `SecretDetectedError` if `block_on_secret=True` and a block rule matches. |
| `replace` | `replace(slot_or_id, new_text, turn_id=None, *, scope="global", agent_id="local", category="Project")` | `IngestAction` | Explicit temporal replacement helper closing the old node's validity span and wiring `Replaces`. |
| `record_feedback` | `record_feedback(mem_id, direction, weight=1.0, *, turn_id=None, agent_id="local")` | `MemoryNode \| None` | Direct Beta evidence update (`direction="+"` or `"-"`) logged to `evidence_log`. Returns `None` if missing. |
| `link` | `link(src_id, dst_id, edge_type, weight=0.85)` | `None` | Manually add a typed edge (e.g., `EdgeType.DERIVED_FROM`, `EdgeType.PROJECT`). Updates `dst.derived_from` automatically on `DERIVED_FROM`. |

### Read, Prefetch & Packing Methods

| Method | Signature | Returns | Notes |
|--------|-----------|---------|-------|
| `recall` | `recall(query, *, scope="global", budget=None, fmt="markdown", force_retrieve=False, tau_now=None)` | `RecallResult` | CNE gate (`0` tok on bypass) → seed scan → batched `h`-hop BFS → batched candidate load → submodular chain-aware knapsack → Markdown or XML-escaped output strictly `<= budget`. |
| `record_concept_transition` | `record_concept_transition(src_hub, dst_hub, *, weight=1.0, tau_now=None)` | `dict[str, float]` | Updates online Markov row `P_trans(dst_hub \| src_hub)` via stochastic EMA. |
| `speculative_prefetch` | `speculative_prefetch(current_hub_id, *, tau_now=None)` | `list[str]` | Populates bounded working set `W_spec` strictly inside active `K_t`. |

### Forensics, Safety & Maintenance Methods

| Method | Signature | Returns | Notes |
|--------|-----------|---------|-------|
| `rollback_tainted` | `rollback_tainted(turn_id, *, dry_run=False)` | `RollbackReport` | Walks forward strictly along `DerivedFrom` (never across `Replaces`), restores falsely closed predecessors, subtracts `evidence_log` deltas down to prior floor, and deletes tainted vertices atomically. |
| `compact` | `compact(*, force=False, tau_now=None)` | `CompactReport` | Crash-safe batched compaction: writes + single `fsync()` to `archive.jsonl` first, then bumps hub tombstones and deletes evicted `L=0` rows in one transaction. |
| `blame` | `blame(mem_id)` | `BlameInfo \| None` | Returns node dict, chronological `evidence_log`, `replaces_chain` (noting cold-archived predecessors), `derived_children`, and `scoped_forks`. |
| `snapshot_at` | `snapshot_at(tau, *, scope="global")` | `list[MemoryNode]` | Time-travel: returns all `L=0` nodes observed by, valid at, eligible at, and scope-compatible with clock `tau`. |
| `reindex` | `reindex(new_embedder)` | `int` | Re-embeds every stored node under `new_embedder`, updates `meta`, and rebuilds `_hot_vecs`. Returns node count. |
| `verify_archive` | `verify_archive()` | `tuple[bool, int, str]` | Recomputes every SHA-256 hash link in `archive.jsonl`. Returns `(ok, records_verified, status_message)`. |
| `stats` | `stats()` | `dict[str, Any]` | Live tier counts, scope breakdown, `spec_working_set`, `cne_bypass_rate`, `avg_budget_fill`, `prefetch_hit_rate`, and raw counters. |

---

## 2. `ChronoConfig` (`chronohmg.ChronoConfig`)

Helpers:
- `cfg.validate() -> None` — raises `ValueError` on out-of-range fields.
- `ChronoConfig.from_file(path) -> ChronoConfig` — loads `.json` or `.toml` (TOML needs Python 3.11+).
- `cfg.with_env_overrides(prefix="CHRONOHMG_") -> ChronoConfig` — applies `CHRONOHMG_<UPPER_FIELD>` overrides.

### Complete Field Table

| Group | Field | Type | Default | Description |
|-------|-------|------|--------:|-------------|
| **Importance** | `w_f`, `w_x`, `w_z`, `w_a` | `float` | `1.0`, `0.8`, `0.7`, `0.6` | Logit weights for recurrence `F`, salience `X`, centrality `Z`, age `A`. |
| | `mu_age` | `float` | `0.20` | Age penalty decay rate from `tau_upd`. |
| | `theta_importance` | `float` | `0.75` | Minimum `I(m)` required to persist past `CANDIDATE`. |
| | `logit_bias` | `float` | `0.0` | Bias term in `I(m)` sigmoid. |
| | `use_local_centrality` | `bool` | `True` | Use local saturating `d/(d+c)` instead of global `max_degree`. |
| | `centrality_c` | `float` | `1.0` | Saturation constant `c` for local centrality. |
| **Beta Confidence** | `alpha_0`, `beta_0` | `float` | `2.0`, `1.0` | Base strictly positive Beta prior (`C = 0.667`). |
| | `theta_confidence` | `float` | `0.70` | Minimum `C(m)` for `ACTIVE` eligibility. |
| | `recency_discount_gamma` | `float` | `1.0` | Optional exponential drift discount (`1.0` = pure monotonic Beta). |
| **Graph Links** | `theta_link` | `float` | `0.55` | Similarity threshold for creating `SimilarTo` edges. |
| | `lambda_graph` | `float` | `0.20` | Lazy EMA decay parameter for edge weights. |
| | `dedup_sim_threshold` | `float` | `0.88` | Cosine threshold for unslotted duplicate corroboration. |
| | `replace_eps` | `float` | `1e-4` | Epsilon gap closing `[tau_start, tau_shift - eps]`. |
| **Retrieval** | `lambda_fresh` | `float` | `0.012` | Exponential freshness decay rate. |
| | `gamma_hop` | `float` | `0.85` | Per-hop multiplicative attenuation factor. |
| | `seed_k` / `seed_phi` | `int`/`float` | `10` / `0.5` | Top-`k` seed pool and kept fraction `phi`. |
| | `branch_rho` | `float` | `0.5` | Fraction of highest-weight edges expanded per hop. |
| | `max_hops` | `int` | `2` | Maximum BFS expansion hops from seeds. |
| | `token_budget` | `int` | `640` | Hard maximum token count `B` for recalled context. |
| | `header_reserve_tokens` | `int` | `16` | Reserved tokens for Markdown/XML wrapper header. |
| | `dup_theta` / `red_eta` | `float` | `0.85` / `0.65` | Submodular duplicate similarity gate and penalty weight. |
| **Compaction** | `delta_compact` | `float` | `450.0` | Idle logical-clock gap before cold eviction. |
| | `cold_refuted_threshold` | `float` | `0.45` | Confidence floor below which stale nodes qualify as deeply refuted. |
| | `warm_stale_ttl` | `float \| None` | `None` | Optional idle TTL capping warm-stale hot retention. |
| **v2 Features** | `enable_scoped_forks` | `bool` | `True` | Allow disjoint scopes to fork cleanly on the same `slot_key`. |
| | `strict_scope` | `bool` | `False` | If `True`, disables `global` fallback for non-global queries. |
| | `enable_submodular` | `bool` | `True` | Enable redundancy-penalized greedy packing (`F_submod`). |
| | `enable_prefetch` | `bool` | `True` | Merge Markov-prefetched `W_spec` nodes into recall seeds. |
| | `pref_alpha` | `float` | `0.30` | Online EMA learning rate for `P_trans`. |
| | `pref_k_hub` / `pref_m_spec` | `int` | `2` / `4` | Top predicted hubs and max prefetched `L=0` nodes. |
| **Encoding & Safety** | `embed_dim` | `int` | `256` | Vector dimension for default `HashEmbedder`. |
| | `vector_pack` | `str` | `"float32"` | `"float32"` (`F3`) or `"int8"` (`I8` ~4× smaller BLOB). |
| | `max_proposition_chars` | `int` | `512` | Character clip limit inside `normalize_proposition()`. |
| | `strict_secret_redact` | `bool` | `True` | Enable pre-ingest secret scanning. |
| | `block_on_secret` | `bool` | `True` | `True` raises `SecretDetectedError`; `False` masks inline. |
| | `max_events_retained` | `int` | `10_000` | Audit log cap inside `events` table (`0` = unlimited). |
| | `rate_limit_writes_per_min` | `int` | `0` | Per-agent write cap (`0` = disabled; useful for daemons). |

---

## 3. Enums & Exceptions (`chronohmg.models`)

- **`LifecycleState`**: `CANDIDATE`, `VALIDATED`, `ACTIVE`, `STALE`, `ARCHIVED`.
- **`SourceTier`**: `EXPLICIT`, `CONFIRMED`, `INFERRED`, `UNTRUSTED`.
- **`EdgeType`** (11 types): `PARENT_OF`, `CHILD_OF`, `BELONGS_TO`, `SUPPORTS`, `CONTRADICTS`, `REPLACES`, `SCOPED_FORK`, `DERIVED_FROM`, `PROJECT`, `TEMPORAL_VERSION`, `SIMILAR_TO`.
- **`ConflictOutcome`**: `COEXIST`, `CORROBORATE`, `CONTRADICTION`, `TEMPORAL_SHIFT`, `SCOPED_FORK`.
- **Exceptions**: `ChronoHMGError` (base) → `SecretDetectedError(rules: list[str])`, `EmbedderMismatchError`.

---

## 4. Key Result Dataclasses (`chronohmg.models`)

- **`MemoryNode`**: Canonical fields + helpers `is_valid_at(tau_now)`, `is_eligible_for_k(tau_now, theta_c)`, `to_public_dict(include_embedding=False)`.
- **`CandidateDraft(pi, category="Preference", concept_hub=None, slot_key=None, salience=0.65, is_shift=False, is_contradiction=False, tau_end=None, extra_weight=None, replaces_hint=None, derived_from=[])`**
- **`IngestAction(status, mem_id, pi, scope, reason, confidence, importance, replaced_id)`**
- **`IngestResult(turn_id, tau, actions, redacted_rules)`**
- **`RecallResult(query, scope, context, bypassed, tokens_used, budget, memory_ids, edges_used, prefetched_hits, utility_total, candidates_visited, latency_ms, reason)`**
- **`RollbackReport(turn_id, purged, restored, bad_turns, deltas_reversed, dry_run, latency_ms)`**
- **`CompactReport(evicted, remaining_hot, cold_total, bytes_appended)`**
- **`BlameInfo(node, evidence_log, replaces_chain, derived_children, scoped_forks)`**

---

## 5. Protocols (`chronohmg.protocols`) & Adapters (`chronohmg.adapters`)

| Protocol | Required Attributes / Methods | Built-In Mode A | Optional Adapter |
|----------|-------------------------------|-----------------|------------------|
| `Embedder` | `model_id: str`, `dim: int`, `embed_doc(text)`, `embed_query(query)` | `HashEmbedder(dim=256)` | `FastEmbedAdapter`, `OpenAICompatEmbedder` |
| `Extractor` | `extract(text, scope) -> list[CandidateDraft]` | `RuleExtractor()` | `OpenAICompatExtractor(client)` |
| `CNEGate` | `needs_memory(query, known_terms) -> (bool, float)` | `RuleCNEGate()` | Custom class |
| `TokenCounter` | `count(text) -> int` | `HeuristicTokenCounter()` | `TiktokenCounter("cl100k_base")` |
| `ConflictJudge` | `classify(old_pi, new_pi, context) -> str` | `None` (heuristic Table 10) | `OpenAICompatConflictJudge(client)` |

`OpenAICompatClient(base_url=None, api_key=None, model=None, timeout=30.0, max_retries=2, backoff_seconds=0.5)`:
- Env fallbacks: `LLM_BASE_URL` (default Ollama `http://127.0.0.1:11434/v1`), `LLM_API_KEY` (`"ollama"`), `LLM_MODEL` (`"qwen2.5:3b"`).
- Automatically retries HTTP `429`/`500`/`502`/`503`/`504` and transient network errors with exponential backoff.
- Strips ```` ```json ```` markdown fences and raises `ChronoHMGError` on transport or schema errors.
