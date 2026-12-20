# 07. `chronohmgd` Daemon, MCP Server & Live Terminal Dashboard

`chronohmgd` turns `chronohmg` into a **shared local Memory Kernel OS daemon** — zero extra runtime dependencies, pure Python 3.10+ stdlib.

Connect **Claude Desktop, Cursor, Google Antigravity, OpenCode, VS Code, and CLI scripts** to one evolving brain (`~/.chronohmg/brain.db`) with isolated `ScopedFork` namespaces (`repo:<name>`, `personal`, `work`, `global`).

---

## 1. Quick Start (3 Commands)

```powershell
# Terminal 1: Start the localhost HTTP memory kernel daemon
chronohmgd serve

# Terminal 2: Launch the live htop-style terminal dashboard
chronohmgd top

# Check health from any script or terminal
chronohmgd ping
```

*(Also runnable as `python -m chronohmg.daemon.cli <cmd>`.)*

---

## 2. Connecting Your Coding Agents via MCP

Generate exact copy-paste JSON configs for all four major tools:

```powershell
chronohmgd init-config
```

`chronohmgd mcp` supports two automatic modes:
- **Daemon proxy mode (recommended):** If `chronohmgd serve` is running on `http://127.0.0.1:7437`, MCP calls forward over HTTP so every IDE shares one live process and updates `chronohmgd top` in real time.
- **Embedded SQLite WAL fallback:** If the daemon isn't running (or `--standalone` is passed), `chronohmgd mcp` opens `~/.chronohmg/brain.db` directly with WAL locking — zero setup friction.

### Exposed MCP Tools (`7`)
| Tool | Purpose |
|------|---------|
| `memory_recall` | Budgeted, scope-isolated retrieval (CNE `0`-token bypass on general queries) |
| `memory_ingest` | Secret-scanned, Table 10 conflict-checked memory ingestion |
| `memory_feedback` | Upvote (`+`) / contradict (`-`) a memory ID to shift Beta confidence |
| `memory_blame` | Full provenance, evidence deltas, `Replaces` chain, and `ScopedFork` links |
| `memory_timetravel` | Active memory snapshot at historical logical clock `tau` |
| `memory_rollback` | Dry-run (default) or atomic surgical taint rollback |
| `memory_stats` | Hot/cold tier counts, scope summary, CNE bypass rate, budget fill |

### Exposed MCP Resources (`2`)
- `chronohmg://stats` (JSON)
- `chronohmg://scopes` (JSON)

---

## 3. Localhost HTTP REST API (`127.0.0.1:7437`)

| Method | Endpoint | Body / Query | Auth Required |
|--------|----------|--------------|---------------|
| `GET` | `/health` | — | No |
| `GET` | `/v1/stats` | — | Yes (if token set) |
| `GET` | `/v1/scopes` | — | Yes |
| `GET` | `/v1/events` | `?limit=25` | Yes |
| `GET` | `/v1/blame/<mem_id>` | — | Yes |
| `GET` | `/v1/timetravel` | `?tau=5&scope=repo:app` | Yes |
| `GET` | `/v1/verify-archive` | — | Yes |
| `POST` | `/v1/ingest` | `{"text": "...", "scope": "repo:app", "source_tier": "explicit"}` | Yes |
| `POST` | `/v1/recall` | `{"query": "...", "scope": "repo:app", "budget": 640}` | Yes |
| `POST` | `/v1/feedback` | `{"mem_id": "...", "direction": "+", "weight": 1.0}` | Yes |
| `POST` | `/v1/replace` | `{"slot_or_id": "...", "new_text": "...", "scope": "repo:app"}` | Yes |
| `POST` | `/v1/rollback` | `{"turn_id": "...", "dry_run": true}` | Yes |
| `POST` | `/v1/compact` | `{"force": false}` | Yes |

### Security Defaults
- Binds strictly to **`127.0.0.1`** (loopback only). Attempting to bind a non-loopback host (`0.0.0.0`, etc.) **fails loudly** unless `CHRONOHMGD_AUTH_TOKEN` / `--token` is provided.
- Bearer tokens are checked in constant time via `hmac.compare_digest`.
- Enforces `1 MiB` max JSON body (`413`), per-agent write rate limit (`60/min` default, `429`), and pre-ingest secret scanning (`400` returning rule names only, never raw secrets).

---

## 4. Environment Variables (`CHRONOHMGD_*`)

| Variable | Default | Purpose |
|----------|---------|---------|
| `CHRONOHMGD_HOST` | `127.0.0.1` | Bind host |
| `CHRONOHMGD_PORT` | `7437` | Listen port |
| `CHRONOHMGD_DB_PATH` | `~/.chronohmg/brain.db` | SQLite WAL path |
| `CHRONOHMGD_COLD_LOG` | `~/.chronohmg/archive.jsonl` | SHA-256 cold archive path |
| `CHRONOHMGD_BUDGET` | `640` | Default recall token budget |
| `CHRONOHMGD_AUTH_TOKEN` | *(none)* | Optional Bearer token (required if non-loopback) |
| `CHRONOHMGD_RATE_LIMIT_WRITES_PER_MIN` | `60` | Per-agent write rate limit |
| `CHRONOHMGD_COMPACT_INTERVAL_SEC` | `0.0` | Optional background compaction interval |

---

## 5. Offline Dashboard Preview

Even without running `chronohmgd serve`, inspect any database file directly:

```powershell
chronohmgd top --db path\to\brain.db --once
```
