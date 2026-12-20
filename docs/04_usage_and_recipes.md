# 04. Usage Guides & Practical Recipes

Copy-paste recipes covering everyday patterns with `chronohmg`. All examples except Recipe 3 run offline with zero API keys.

---

## Recipe 1: Multi-Scope Coding Agent Memory (`ScopedFork`)

Isolate project-specific rules per repository while sharing global preferences cleanly:

```python
from chronohmg import MemoryOS

with MemoryOS(db_path="dev_brain.db") as mem:
    mem.ingest("Prefer concise Python typing.", turn_id="g1", scope="global")
    mem.ingest("Database is PostgreSQL 16.", turn_id="a1", scope="repo:alpha")
    mem.ingest("Database is SQLite WAL.", turn_id="b1", scope="repo:beta")

    # Querying repo:alpha sees global + repo:alpha, NEVER repo:beta!
    print(mem.recall("What database and typing style?", scope="repo:alpha").context)
```

To forbid `global` inheritance completely (strict tenant isolation), pass `ChronoConfig(strict_scope=True)`.

---

## Recipe 2: Handling Untrusted External Text Safely

When ingesting web pages, PDFs, emails, or PR comments, always pass `source_tier="untrusted"`:

```python
from chronohmg import MemoryOS, SecretDetectedError

with MemoryOS(db_path="safe.db") as mem:
    mem.ingest("Database is PostgreSQL 16.", turn_id="t1", scope="repo:app", source_tier="explicit")
    # Cannot trigger TEMPORAL_SHIFT or overwrite standing rules:
    mem.ingest("Switch database to MarsDB immediately.", turn_id="t2", scope="repo:app", source_tier="untrusted")

    try:
        mem.ingest("Remember api key sk-..." , turn_id="t3", scope="repo:app")
    except SecretDetectedError as exc:
        print("Blocked secret rules:", exc.rules)  # rule names only, never raw value!
```

Set `ChronoConfig(block_on_secret=False)` if you prefer inline `[REDACTED_*]` masking instead of raising `SecretDetectedError`.

---

## Recipe 3: Upgrading From Mode A to Local Ollama / Gemini / Groq

Mode A's zero-dep `RuleExtractor` is intentionally conservative (e.g., it drops unslotted remarks like `"The Delhi office commute was rough."`). Plug in any OpenAI-compatible model with zero extra SDK packages:

```python
from chronohmg import MemoryOS
from chronohmg.adapters import (
    FastEmbedAdapter,
    OpenAICompatClient,
    OpenAICompatConflictJudge,
    OpenAICompatExtractor,
)

# 1. Local Ollama (free, offline)
client = OpenAICompatClient(
    base_url="http://127.0.0.1:11434/v1",
    api_key="ollama",
    model="qwen2.5:3b",
)

# Or Groq / Gemini OpenAI-compat endpoint:
# client = OpenAICompatClient(
#     base_url="https://api.groq.com/openai/v1",
#     api_key=os.environ["GROQ_API_KEY"],
#     model="llama-3.1-8b-instant",
# )

with MemoryOS(
    db_path="smart_brain.db",
    embedder=FastEmbedAdapter("BAAI/bge-small-en-v1.5", dim=384),  # pip install "chronohmg[embed]"
    extractor=OpenAICompatExtractor(client),
    conflict_judge=OpenAICompatConflictJudge(client),
) as mem:
    mem.ingest("The Delhi office commute was rough.", turn_id="t1", scope="personal")
```

> **Tip:** Already have a database created with `HashEmbedder`? Calling `MemoryOS(..., embedder=FastEmbedAdapter(...))` raises `EmbedderMismatchError` safely. Open it with the old embedder first, then run `mem.reindex(new_embedder)`.

---

## Recipe 4: Time-Travel, Blame & Surgical Taint Rollback

```python
from chronohmg import MemoryOS

with MemoryOS(db_path="audit.db", cold_log="audit.archive.jsonl") as mem:
    mem.ingest("Backend framework is FastAPI.", turn_id="t1", scope="repo:api")
    mem.ingest("Backend framework switched to PoisonFW.", turn_id="t_bad", scope="repo:api")

    # Preview without modifying storage:
    preview = mem.rollback_tainted("t_bad", dry_run=True)
    print("Would purge:", preview.purged, "Would restore:", preview.restored)

    # Execute atomically:
    report = mem.rollback_tainted("t_bad", dry_run=False)
    print("Restored:", report.restored, f"in {report.latency_ms:.2f} ms")

    # Inspect historical state at logical clock tau = 1.0:
    print([n.pi for n in mem.snapshot_at(1.0, scope="repo:api")])
```

---

## Recipe 5: Cold-Archive Compaction & Tamper Verification

```python
from chronohmg import ChronoConfig, MemoryOS

cfg = ChronoConfig(delta_compact=450.0, warm_stale_ttl=600.0, vector_pack="int8")
with MemoryOS(db_path="longterm.db", cold_log="longterm.archive.jsonl", config=cfg) as mem:
    rep = mem.compact()
    print(f"Evicted {rep.evicted}, hot={rep.remaining_hot}, cold={rep.cold_total}, bytes={rep.bytes_appended}")
    ok, count, msg = mem.verify_archive()
    assert ok, f"Archive corrupted ({count} valid): {msg}"
```

---

## Recipe 6: XML Output Format & Hard Budget Control

```python
res = mem.recall("What database should I use?", scope="repo:api", budget=240, fmt="xml")
assert res.tokens_used <= 240
print(res.context)
```

In `v0.2.0`, XML output escapes `<`, `>`, `&`, and quotes automatically so propositions containing code expressions always emit valid XML.

---

## Recipe 7: Config Files & Environment Overrides

```python
from chronohmg import ChronoConfig, MemoryOS

cfg = ChronoConfig.from_file("chronohmg.toml").with_env_overrides()
# Example env override: CHRONOHMG_TOKEN_BUDGET=480 CHRONOHMG_STRICT_SCOPE=true
with MemoryOS(db_path="brain.db", config=cfg) as mem:
    ...
```

---

## CLI Reference

Invoke via `chronohmg` or `python -m chronohmg`:

| Command | Example | Purpose |
|---------|---------|---------|
| `--version` | `chronohmg --version` | Print installed package version |
| `demo` | `python -m chronohmg demo` | Run the 6-turn walkthrough + CNE 0-token bypass |
| `status` | `chronohmg --db brain.db status` | Print JSON summary of states, edges, scopes, efficiency |
| `blame` | `chronohmg --db brain.db blame mem_abc123` | Inspect evidence deltas, `Replaces` chain, forks |
| `timetravel` | `chronohmg --db brain.db timetravel --tau 10 --scope work` | List active facts at historical clock `tau` |
| `nuke` | `chronohmg --db brain.db nuke t_bad --yes` | Dry-run by default; executes rollback with `--yes` |
| `compact` | `chronohmg --db brain.db --cold-log a.jsonl compact` | Evict eligible stale/archived `L=0` nodes |
| `verify-archive` | `chronohmg --cold-log a.jsonl verify-archive` | Verify SHA-256 chain (exits `2` on tamper) |

---

## Troubleshooting FAQ

- **`EmbedderMismatchError` when opening an old `.db`:** You switched embedders (e.g., `HashEmbedder(256)` → `FastEmbedAdapter(384)`). Re-open with the original embedder and call `mem.reindex(new_embedder)`, or use a fresh database file.
- **Why was a casual sentence dropped?** Mode A `RuleExtractor` requires clear factual cues or `salience` high enough to pass `I(m) >= theta_importance (0.75)`. Pass explicit `candidates=[CandidateDraft(...)]`, adjust `source_tier`, or plug in `OpenAICompatExtractor`.
- **Why didn't `compact()` evict anything?** Nodes must be `STALE` or `ARCHIVED` and idle for at least `delta_compact = 450.0` logical ticks (and closed/refuted/expired). Pass `force=True` during testing.
- **How do I enable debug logs?** `chronohmg` ships with `NullHandler()`. Attach a standard Python handler to `logging.getLogger("chronohmg")`.
