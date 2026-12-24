# 07. Connect Your Brain — `chronohmgd` Daemon, MCP, Handoffs & Local Console (`v0.7.5`)

`chronohmgd` turns `chronohmg` into a **shared, zero-dependency local Memory Kernel OS daemon** (pure Python 3.10+ stdlib — no external runtime packages, no cloud account, no external CDNs).

Connect **Claude Code, Claude Desktop, Cursor, OpenCode, Google Antigravity, and Codex** to one evolving brain (`~/.chronohmg/brain.db`) with automatic **git-repo scoping** (`repo:<slug>`), live **token-exhaustion handoffs**, deterministic `AGENTS.md` / `.cursor/rules/chronohmg.mdc` mirroring, and a live local web console at `http://127.0.0.1:7437/ui`.

---

## 1. Quick Start: Connect Everything in 4 Commands

```powershell
# 1. Connect coding agents (safe atomic JSON/TOML merge + .chronohmg.bak backup,
#    Claude Code SessionStart/Stop hooks, repo AGENTS.md / .cursor/rules mirror,
#    and an isolated MCP stdio smoke test)
chronohmgd connect --repo-dir .

# 2. Verify Python executable, daemon health, SQLite WAL, cold archive, and every IDE config
chronohmgd doctor --repo-dir . --probe-mcp

# 3. Start the localhost HTTP memory kernel daemon (or install auto-start service below)
chronohmgd serve

# 4. Open the local Brain Console or terminal monitor
chronohmgd ui --open       # opens http://127.0.0.1:7437/ui
chronohmgd top             # htop-style terminal dashboard
chronohmgd ping            # health check
```

*(Every command also works as `python -m chronohmg.daemon.cli <cmd>`. Generated IDE configs always invoke `<sys.executable> -m chronohmg.daemon.cli mcp ...` instead of bare `chronohmgd`, preventing Windows `PATH` failures.)*

### Useful `connect` Flags

| Flag | Purpose |
|------|---------|
| `--targets claude_code cursor codex` | Limit connection to specific agents (default: all 6) |
| `--repo-dir <path>` | Also sync `AGENTS.md`, `CLAUDE.md`, and `.cursor/rules/chronohmg.mdc` |
| `--dry-run` | Preview exact config changes without writing any files |
| `--no-hooks` | Skip installing Claude Code `SessionStart` / `Stop` hooks |
| `--git-hook` | Append a non-blocking `.git/hooks/post-commit` memory hook |
| `--no-probe` | Skip the temp-DB MCP stdio smoke test |
| `--url <url>` / `--db <path>` | Custom daemon URL or SQLite DB path |

> **Safety guarantee:** Before editing any existing config file, `chronohmgd connect` creates a `.chronohmg.bak` backup and merges only the `chronohmg` entry, preserving every unrelated key. If an existing JSON file is malformed or corrupt, it refuses to overwrite it and reports `error_corrupt_json`.

---

## 2. Exact OS Config Paths for All 6 Agents

| Agent | OS | Config File(s) | Key / Managed Block |
|-------|----|----------------|---------------------|
| **Claude Code** | Windows / macOS / Linux | `~/.claude.json` + `~/.claude/settings.json` | `mcpServers.chronohmg` + `hooks.SessionStart` / `hooks.Stop` |
| **Claude Desktop** | Windows | `%APPDATA%\Claude\claude_desktop_config.json` | `mcpServers.chronohmg` |
| **Claude Desktop** | macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` | `mcpServers.chronohmg` |
| **Claude Desktop** | Linux | `~/.config/Claude/claude_desktop_config.json` | `mcpServers.chronohmg` |
| **Cursor** | All OS | `~/.cursor/mcp.json` + `<repo>/.cursor/rules/chronohmg.mdc` | `mcpServers.chronohmg` + managed MDC rule (`alwaysApply: true`) |
| **OpenCode** | All OS | `~/.config/opencode/opencode.json` | `mcp.chronohmg` (`type: "local"`, `command: [...]`, `enabled: true`) |
| **Antigravity** | All OS | `~/.gemini/antigravity/mcp_config.json` | `mcpServers.chronohmg` |
| **Codex** | All OS | `~/.codex/config.toml` | Managed TOML block between `# chronohmg:start` and `# chronohmg:end` |

To print raw copy-paste configs without modifying any files:

```powershell
chronohmgd init-config
```

### Automatic Git-Repo Scoping (`ScopedFork`)

When `default_scope` is `"global"` and `auto_scope` is enabled (default), `chronohmgd` walks parent directories looking for `.git`:
- Reads `[remote "origin"] url = ...` from `.git/config` (handles HTTPS and SSH `git@github.com:org/repo.git`, strips `.git` and unsafe characters).
- Falls back to the worktree directory name if `.git` is a file (worktree or submodule).
- Returns `repo:<slug>` (lowercase `[a-z0-9._-]`, max 48 chars), keeping `repo:billing` strictly isolated from `repo:other`.
- Falls back to `"global"` when no `.git` directory exists.

---

## 3. Walkthrough: Codex Tokens Exhausted → Claude Code → OpenCode → Antigravity

No manual context copy-paste required. All agents share the same local SQLite WAL database and repo scope.

### Step 1 — Working in **Codex** (near token limit)
Codex records durable decisions via `memory_ingest` (or `POST /v1/ingest`) and saves a checkpoint via `memory_handoff_save` (or CLI):

```powershell
chronohmgd handoff save `
  --agent-id codex `
  --task "Auth migration" `
  --summary "We use ruff instead of flake8 in CI. Use JWT auth on API routes." `
  --files "auth.py" `
  --next "Add refresh token test"
```

### Step 2 — Switch to **Claude Code**
- On launch, the `SessionStart` hook (or calling MCP tool `memory_handoff_resume`) pulls the compact, token-budgeted handoff brief directly from `chronohmgd` — exact task, `auth.py`, `Add refresh token test`, and active repo rules.
- Claude Code replaces the lint rule (`biome` instead of `ruff`), updates memory via `memory_ingest` / `POST /v1/replace`, and saves a new checkpoint (`--agent-id claude-code`) when finishing or running low on tokens.

### Step 3 — Switch to **OpenCode**
- OpenCode calls `memory_handoff_resume` (via MCP) and immediately sees **Claude Code's latest checkpoint** and the updated `biome` rule — superseded rules are closed by ChronoHMG's `Replaces` span, not returned as stale facts.

### Step 4 — Switch to **Antigravity** or **Cursor**
- **Antigravity** calls `memory_recall` for project rules (within hard token budget `B`) while general questions like `"What is 2 + 2?"` hit the CNE gate at **`0` prompt tokens**.
- **Cursor** reads `<repo>/AGENTS.md` and `<repo>/.cursor/rules/chronohmg.mdc` kept up to date by `chronohmgd sync` (and invokes MCP tools whenever needed).
- Open `http://127.0.0.1:7437/ui` (or call `GET /v1/agents`) to watch all connected agents, live read/write counts, CNE bypass %, DB footprint, and the copy-ready handoff prompt in real time.

---

## 4. Handoff, Sync & Auto-Start Service Commands

### `chronohmgd handoff`

```powershell
# Save a structured checkpoint (secret-scanned; blocks raw API keys/tokens)
chronohmgd handoff save --task "Billing webhook retry" --summary "Switched to idempotency keys" `
  --next "Add 429 backoff test" --files "webhooks.py" "test_webhooks.py" --blockers "None" --agent-id codex

# Resume with a compact, token-budgeted Markdown handoff brief (or --json)
chronohmgd handoff resume --budget 480 --next-agent claude-code
chronohmgd handoff resume --scope repo:billing --json
```

### `chronohmgd sync`

```powershell
# Update AGENTS.md, CLAUDE.md, and .cursor/rules/chronohmg.mdc (strictly idempotent)
chronohmgd sync --repo-dir . --budget 480
chronohmgd sync --repo-dir . --dry-run
```

- Updates **only** the content between `<!-- chronohmg:start -->` and `<!-- chronohmg:end -->`. All user text outside those markers is preserved byte-for-byte.
- Scans every line with `scan_and_redact` before writing so secrets can never leak into repo rule files.

### `chronohmgd service` (User-Level Auto-Start, Zero Admin Rights)

```powershell
chronohmgd service install             # Register user-level login launcher
chronohmgd service install --dry-run   # Print exact OS file path & contents without writing
chronohmgd service status              # Check whether launcher is installed
chronohmgd service uninstall           # Remove launcher cleanly
```

| OS | User-Level Service File |
|----|-------------------------|
| **Windows** | Startup folder launcher `chronohmgd-start.vbs` (hidden `pythonw.exe` / `python.exe`, zero flashing console) |
| **macOS** | `~/Library/LaunchAgents/dev.chronohmg.daemon.plist` |
| **Linux** | `~/.config/systemd/user/chronohmgd.service` |

### `chronohmgd hook` (Deterministic, Non-Blocking)

```powershell
chronohmgd hook session-start --cwd . --agent-id claude-code
chronohmgd hook stop --cwd . --agent-id claude-code          # reads optional JSON on stdin
chronohmgd hook post-commit --cwd .                          # reads latest git commit subject
```

Hooks use short HTTP timeouts (`<= 1.5s`), fall back gracefully when the daemon is offline, scan/redact secrets before storing anything, and always exit `0` cleanly on unexpected errors so they never block an IDE or git commit.

### `chronohmgd doctor`

```powershell
chronohmgd doctor --repo-dir . --probe-mcp
chronohmgd doctor --repo-dir . --json
```

Checks Python version & `sys.executable`, whether `chronohmgd` is on `PATH`, daemon `/health`, SQLite WAL DB existence & footprint, cold-archive SHA-256 chain integrity, active embedder backend, every known IDE config (connected / missing / wrong command / corrupt JSON), repo `AGENTS.md` & `.cursor/rules/chronohmg.mdc` sync status, and an optional live MCP stdio probe.

---

## 5. Local Brain Console (`http://127.0.0.1:7437/ui`)

Served directly from `chronohmgd serve` as a **single self-contained HTML5 page**:
- **Zero external requests:** system sans + monospace font stacks, inline SVG favicon, no CDN URLs.
- **Strict XSS & CSP hardening:** `Content-Security-Policy` locked to `'self'` (`default-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, and dynamic rows built strictly via `document.createElement` + `.textContent` (never `innerHTML` with API data).
- **Dark (`#0B0B0B`) ↔ Light (`#ECE8E1`)** toggle persisted in `localStorage`, `#FF5D1F` burnt-orange accent, responsive at desktop (`1440×900`) and mobile (`390×844`).
- **Live views (keys `1`–`6`, SSE `/v1/stream` with automatic 4.5 s polling fallback):**
  1. **Overview (`1`)** — Connected agents network graph, `"Where did I leave off?"` handoff card, KPI strip, memory composition bar, recent activity, and quick checkpoint save.
  2. **Memories (`2`)** — Searchable vault with inline Edit, Delete, Undo (`POST /v1/nodes/restore`), and durable rule ingestion.
  3. **Activity (`3`)** — Filterable cross-agent audit feed.
  4. **Connections (`4`)** — One-click Preview / Connect / Disconnect for all 6 coding agents.
  5. **Workbench (`5`)** — Interactive Recall, `AGENTS.md` Sync, Rollback JSON, and System Info tools.
  6. **Time-Travel (`6`)** — Logical-clock `τ` slider (`GET /v1/timetravel`) with event ticks, **Load Demo Scenario** button, two-column **Purged (tainted)** vs. **Restored (prior truth)** dry-run diff + **Confirm Rollback** (`POST /v1/rollback`), and clickable **Provenance & Conflict Chain** (`GET /v1/blame/<id>`).
- **Locked-down local auth:** Paste `daemon.token` in the inline **Unlock local daemon** bar to exchange it for an `HttpOnly; SameSite=Strict` session cookie (writes also send `X-ChronoHMG-UI: 1`).

---

## 6. MCP Server (`9` Tools & `3` Resources)

`chronohmgd mcp` supports two automatic modes:
- **Daemon proxy mode (recommended):** If `chronohmgd serve` is reachable, calls forward over HTTP so every agent updates `/ui` and `chronohmgd top` live.
- **Embedded SQLite WAL fallback:** If the daemon is offline (or `--standalone` is passed), opens `~/.chronohmg/brain.db` directly with WAL locking.

### Exposed MCP Tools (`9`)

| Tool | Purpose |
|------|---------|
| `memory_recall` | Budgeted, scope-isolated retrieval (CNE `0`-token bypass on general queries) |
| `memory_ingest` | Secret-scanned, Table 10 conflict-checked memory ingestion |
| `memory_feedback` | Upvote (`+`) / contradict (`-`) a memory ID to shift Beta confidence |
| `memory_blame` | Full provenance, evidence deltas, `Replaces` chain, and `ScopedFork` links |
| `memory_timetravel` | Active memory snapshot at historical logical clock `tau` |
| `memory_rollback` | Dry-run (default) or atomic surgical taint rollback |
| `memory_stats` | Hot/cold tier counts, scope summary, CNE bypass rate, budget fill |
| `memory_handoff_save` | Secret-scanned checkpoint save (`task`, `summary`, `next_steps`, `files_touched`, `blockers`) |
| `memory_handoff_resume` | Compact token-budgeted handoff brief for immediate continuation in the next agent |

### Exposed MCP Resources (`3`)

- `chronohmg://stats` (JSON)
- `chronohmg://scopes` (JSON)
- `chronohmg://handoff` (JSON)

---

## 7. Localhost HTTP REST API (`127.0.0.1:7437`)

| Method | Endpoint | Body / Query | Auth Required |
|--------|----------|--------------|---------------|
| `GET` | `/health` | — | No |
| `GET` | `/` or `/ui` | Local Brain Console HTML | No *(UI prompts for Bearer token if set)* |
| `GET` | `/v1/stats` | — *(includes `footprint` & `connected_agents_count`)* | Yes (if token set) |
| `GET` | `/v1/agents` | — *(per-agent counts, timestamps & `footprint`)* | Yes |
| `GET` | `/v1/scopes` | — | Yes |
| `GET` | `/v1/events` | `?limit=40&scope=...` | Yes |
| `GET` | `/v1/handoff` | `?scope=...&budget=480&next_agent=...` | Yes |
| `GET` | `/v1/blame/<mem_id>` | — | Yes |
| `GET` | `/v1/timetravel` | `?tau=5&scope=repo:app` | Yes |
| `GET` | `/v1/verify-archive` | — | Yes |
| `POST` | `/v1/ingest` | `{"text": "...", "scope": "repo:app", "source_tier": "explicit", "agent_id": "codex"}` | Yes |
| `POST` | `/v1/recall` | `{"query": "...", "scope": "repo:app", "budget": 640, "agent_id": "antigravity"}` | Yes |
| `POST` | `/v1/handoff` | `{"task": "...", "summary": "...", "next_steps": [...], "files_touched": [...], "blockers": [...], "scope": "repo:app", "agent_id": "codex"}` | Yes |
| `POST` | `/v1/sync` | `{"repo_dir": "...", "scope": "repo:app", "budget": 480}` | Yes |
| `POST` | `/v1/feedback` | `{"mem_id": "...", "direction": "+", "weight": 1.0}` | Yes |
| `POST` | `/v1/replace` | `{"slot_or_id": "...", "new_text": "...", "scope": "repo:app"}` | Yes |
| `POST` | `/v1/rollback` | `{"turn_id": "...", "dry_run": true}` | Yes |
| `POST` | `/v1/compact` | `{"force": false}` | Yes |

Clients may identify themselves via `agent_id` in the JSON payload or via the `X-ChronoHMG-Agent` HTTP header.

### Security Defaults
- Binds strictly to **`127.0.0.1`** (loopback only). Attempting to bind a non-loopback host (`0.0.0.0`, etc.) **fails loudly** unless `CHRONOHMGD_AUTH_TOKEN` / `--token` is provided.
- Bearer tokens are verified in constant time via `hmac.compare_digest`.
- Enforces `1 MiB` max JSON body (`413`), rejects `Transfer-Encoding: chunked` and `NaN`/`Infinity` (`400`), enforces per-agent write rate limiting (`60/min` default, `429`), and runs pre-ingest secret scanning (`400 {"error":"secret_blocked","rules":[...]}` — never echoing raw secrets).

---

## 8. Low Memory & Disk Footprint

`chronohmgd` is designed to stay tiny even across thousands of turns and multiple agents:
- **Bounded activity ring buffer:** `AgentActivityTracker` caps in-memory events at `max_handoff_events` (default `200`), truncating summaries to `<= 160` characters.
- **Hot/Cold tiering & compaction:** Run `POST /v1/compact` (or click **`Compact Now`** in `/ui`, or set `CHRONOHMGD_COMPACT_INTERVAL_SEC`) to move stale/low-confidence nodes out of hot `L=0` storage into the append-only SHA-256-chained `archive.jsonl`. Verify archive integrity anytime via `GET /v1/verify-archive`.
- **Tiny on-disk footprint:** Tracked live in `db_footprint` (`db_bytes`, `wal_bytes`, `cold_bytes`, `checkpoint_bytes`), surfaced in `/v1/stats`, `/v1/agents`, `/ui`, and `chronohmgd doctor`.
- **Small sidecar checkpoint file:** Latest handoff checkpoint per scope lives in `checkpoints.json` beside `brain.db`, written atomically (temp file + replace) and skipped for `:memory:`.

---

## 9. Environment Variables (`CHRONOHMGD_*`)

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
| `CHRONOHMGD_AUTO_SCOPE` | `true` | Auto-derive `repo:<slug>` scope from `.git` |
| `CHRONOHMGD_AUTO_SYNC_PATH` | *(none)* | Optional repo path auto-synced on `POST /v1/handoff` |
| `CHRONOHMGD_MAX_HANDOFF_EVENTS` | `200` | Ring buffer cap for live activity feed |
| `CHRONOHMGD_DEFAULT_AGENT_ID` | `cli` | Default agent ID when not specified |

---

## 10. Troubleshooting

| Symptom | Cause & Fix |
|---------|-------------|
| **`'chronohmgd' is not recognized` on Windows** | Python's `Scripts\` folder isn't on `PATH`. Run `python -m chronohmg.daemon.cli doctor` — IDE configs generated by `chronohmgd connect` and `init-config` already use `sys.executable -m chronohmg.daemon.cli mcp`, so IDEs work regardless of `PATH`. |
| **`doctor` reports `error_corrupt_json`** | An existing IDE JSON config contains invalid JSON. `connect` intentionally refused to wipe it. Fix the syntax error (or restore from `.chronohmg.bak`) and re-run `chronohmgd connect`. |
| **`400 secret_blocked` on ingest or handoff** | Text matched a secret shield rule (`openai_key`, `github_pat`, `aws_access_key`, etc.). Remove the raw credential and retry; raw keys are never stored or written to `AGENTS.md` / `.mdc` / `checkpoints.json`. |
| **`401 Unauthorized` in `/ui`** | Daemon was started with `CHRONOHMGD_AUTH_TOKEN` / `--token`. Paste the Bearer token in the inline `/ui` token bar (stored in `sessionStorage` only). |
| **Agent doesn't see another agent's handoff** | Confirm both agents resolved the same `repo:<slug>` scope (run `chronohmgd handoff resume --json` or check `/v1/scopes` and `/v1/agents`). Cross-repo scopes are isolated by design. |
| **Daemon not running when IDE starts** | No problem: `chronohmgd mcp` falls back automatically to embedded SQLite WAL mode on `~/.chronohmg/brain.db`. Run `chronohmgd service install` to keep `chronohmgd serve` always on at login. |
| **Offline dashboard inspection** | Run `chronohmgd top --db path\to\brain.db --once` even without a running daemon. |
