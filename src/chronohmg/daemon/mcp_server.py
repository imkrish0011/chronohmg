"""Zero-dependency MCP (Model Context Protocol) JSON-RPC 2.0 stdio server.

Allows Claude Desktop, Cursor, Google Antigravity, OpenCode, Codex, VS Code, or
any MCP-compatible client to share one self-evolving ChronoHMG brain across tools.
Supports both **HTTP daemon proxy mode** (talking to a running ``chronohmgd serve``
so dashboard metrics update live) and **embedded SQLite WAL mode**.
"""

from __future__ import annotations

import json
import logging
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict
from typing import Any, TextIO

from .. import __version__
from ..models import ChronoHMGError, SecretDetectedError
from ..mos import MemoryOS
from .scope import detect_repo_scope, sanitize_scope
from .tracker import AgentActivityTracker, derive_checkpoint_path

logger = logging.getLogger("chronohmg.mcp")

MCP_PROTOCOL_VERSION = "2024-11-05"

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory_recall",
        "description": (
            "Retrieve relevant, high-confidence, scope-isolated user/project memories "
            "within a strict token budget. Automatically bypasses general knowledge "
            "questions at 0 tokens via the 3-tier CNE gate."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "User query or current task description."},
                "scope": {"type": "string", "description": "Namespace scope (e.g. 'global', 'personal', 'repo:myproj').", "default": "global"},
                "budget": {"type": "integer", "description": "Optional hard token budget ceiling."},
                "fmt": {"type": "string", "enum": ["markdown", "xml"], "default": "markdown"},
                "force_retrieve": {"type": "boolean", "default": False},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_ingest",
        "description": (
            "Ingest a durable fact, decision, or preference into ChronoHMG. "
            "Runs pre-ingest secret scanning, scope-aware Table 10 conflict checks, "
            "and positive-prior Beta confidence scoring."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Utterance or factual rule to evaluate."},
                "scope": {"type": "string", "default": "global"},
                "turn_id": {"type": "string", "description": "Optional provenance turn identifier."},
                "source_tier": {
                    "type": "string",
                    "enum": ["explicit", "inferred", "untrusted"],
                    "default": "explicit",
                },
                "agent_id": {"type": "string", "default": "mcp"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "memory_feedback",
        "description": "Upvote ('+') or contradict ('-') a stored memory ID to shift its Beta confidence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mem_id": {"type": "string"},
                "direction": {"type": "string", "enum": ["+", "-"]},
                "weight": {"type": "number", "default": 1.0},
            },
            "required": ["mem_id", "direction"],
        },
    },
    {
        "name": "memory_blame",
        "description": "Inspect provenance, Beta evidence log, Replaces chain, and ScopedFork links for a memory ID.",
        "inputSchema": {
            "type": "object",
            "properties": {"mem_id": {"type": "string"}},
            "required": ["mem_id"],
        },
    },
    {
        "name": "memory_timetravel",
        "description": "Return memories valid and active at a historical logical clock value tau.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tau": {"type": "number"},
                "scope": {"type": "string", "default": "global"},
            },
            "required": ["tau"],
        },
    },
    {
        "name": "memory_rollback",
        "description": "Preview (dry_run=true) or execute surgical causal taint rollback for a bad turn_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "string"},
                "dry_run": {"type": "boolean", "default": True},
            },
            "required": ["turn_id"],
        },
    },
    {
        "name": "memory_stats",
        "description": "Return hot/cold tier counts, scope summary, CNE bypass rate, and budget efficiency stats.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "memory_handoff_save",
        "description": (
            "Save a secret-scanned cross-agent handoff checkpoint for the current repo scope "
            "and ingest the task summary into ChronoHMG so the next coding agent can resume seamlessly."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Short active task title."},
                "summary": {"type": "string", "description": "Concise current state and key decisions."},
                "next_steps": {"type": "array", "items": {"type": "string"}, "default": []},
                "files_touched": {"type": "array", "items": {"type": "string"}, "default": []},
                "blockers": {"type": "array", "items": {"type": "string"}, "default": []},
                "scope": {"type": "string", "description": "Optional repo scope override."},
                "agent_id": {"type": "string", "description": "Optional source agent identifier."},
            },
            "required": ["task", "summary"],
        },
    },
    {
        "name": "memory_handoff_resume",
        "description": (
            "Fetch a compact token-budgeted Markdown handoff brief containing the latest checkpoint "
            "and active high-confidence ChronoHMG rules for resuming work in another coding agent."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "description": "Optional repo scope override."},
                "budget": {"type": "integer", "default": 480, "description": "Hard token budget ceiling."},
                "next_agent": {"type": "string", "description": "Agent name taking over the task."},
                "cwd": {"type": "string", "description": "Optional repository path to harvest newer sessions from."},
            },
        },
    },
]

_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "chronohmg://stats",
        "name": "ChronoHMG Stats",
        "description": "Live memory tier counts, CNE bypass rate, and token efficiency metrics.",
        "mimeType": "application/json",
    },
    {
        "uri": "chronohmg://scopes",
        "name": "ChronoHMG Scopes",
        "description": "Active ScopedFork namespaces and per-state L=0 memory counts.",
        "mimeType": "application/json",
    },
    {
        "uri": "chronohmg://handoff",
        "name": "ChronoHMG Handoff",
        "description": "Latest cross-agent handoff brief and active rules for the current repository scope.",
        "mimeType": "application/json",
    },
]


class _HTTPBackend:
    """Minimal stdlib HTTP client forwarding MCP tool calls to a running ``chronohmgd serve``."""

    def __init__(
        self,
        base_url: str,
        auth_token: str | None = None,
        agent_id: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        from .auth import read_local_token

        self.base_url = base_url.rstrip("/")
        self.auth_token = auth_token if auth_token is not None else read_local_token()
        self.agent_id = agent_id
        self.timeout = timeout

    def _headers(self, *, agent_id: str | None = None) -> dict[str, str]:
        h: dict[str, str] = {"Content-Type": "application/json"}
        if self.auth_token:
            h["Authorization"] = f"Bearer {self.auth_token}"
        eff_agent = agent_id or self.agent_id
        if eff_agent:
            h["X-ChronoHMG-Agent"] = eff_agent
        return h

    def get(self, path: str, *, agent_id: str | None = None) -> dict[str, Any]:
        """Perform an authenticated GET request and decode JSON."""
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            headers=self._headers(agent_id=agent_id),
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ChronoHMGError(f"Daemon returned non-object JSON for GET {path}")
                return parsed
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ChronoHMGError(f"Daemon HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            raise ChronoHMGError(f"Daemon unreachable at {self.base_url}: {exc}") from exc

    def post(self, path: str, payload: dict[str, Any], *, agent_id: str | None = None) -> dict[str, Any]:
        """Perform an authenticated POST JSON request and decode JSON."""
        data = json.dumps(payload, allow_nan=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=self._headers(agent_id=agent_id),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ChronoHMGError(f"Daemon returned non-object JSON for POST {path}")
                return parsed
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ChronoHMGError(f"Daemon HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            raise ChronoHMGError(f"Daemon unreachable at {self.base_url}: {exc}") from exc


def daemon_is_alive(base_url: str, timeout: float = 0.8) -> bool:
    """Return ``True`` if a ``chronohmgd serve`` instance responds on ``/health``."""
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/health", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and data.get("ok") is True and "version" in data
    except Exception:
        return False


def _parse_str_list(raw: Any, field_name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"'{field_name}' must be a list of strings")
    return list(raw)


def _require_str(args: dict[str, Any], field_name: str) -> str:
    if field_name not in args:
        raise ValueError(f"'{field_name}' string is required")
    val = args[field_name]
    if not isinstance(val, str):
        raise ValueError(f"'{field_name}' must be a string")
    return val


def _optional_str(args: dict[str, Any], field_name: str, default: str) -> str:
    val = args.get(field_name)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"'{field_name}' must be a string")
    return val


def _parse_non_neg_int(raw: Any, field_name: str, *, default: int | None = None) -> int | None:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"'{field_name}' must be an integer >= 0")
    if raw < 0:
        raise ValueError(f"'{field_name}' must be >= 0")
    return raw


def _parse_finite_float(raw: Any, field_name: str, *, positive: bool = False) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        qual = " > 0" if positive else ""
        raise ValueError(f"'{field_name}' must be a finite number{qual}")
    val = float(raw)
    if not math.isfinite(val) or (positive and val <= 0.0):
        qual = " > 0" if positive else ""
        raise ValueError(f"'{field_name}' must be a finite number{qual}")
    return val


def _optional_bool(args: dict[str, Any], field_name: str, default: bool) -> bool:
    val = args.get(field_name)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ValueError(f"'{field_name}' must be a boolean")
    return val


class MCPServer:
    """Line-delimited JSON-RPC 2.0 MCP server backed by either HTTP daemon or embedded :class:`MemoryOS`."""

    def __init__(
        self,
        *,
        mem: MemoryOS | None = None,
        daemon_url: str | None = None,
        auth_token: str | None = None,
        default_scope: str = "global",
        agent_id: str | None = None,
        repo_cwd: str | None = None,
        auto_scope: bool = True,
        tracker: AgentActivityTracker | None = None,
    ) -> None:
        if mem is None and daemon_url is None:
            raise ValueError("MCPServer requires either 'mem' or 'daemon_url'.")
        self.mem = mem
        self.agent_id = agent_id.strip() if isinstance(agent_id, str) and agent_id.strip() else "mcp"
        self.repo_cwd = repo_cwd
        self.auto_scope = auto_scope
        self.http = (
            _HTTPBackend(daemon_url, auth_token=auth_token, agent_id=self.agent_id)
            if daemon_url
            else None
        )
        raw_scope = sanitize_scope(default_scope)
        if raw_scope == "global" and auto_scope:
            self.default_scope = detect_repo_scope(repo_cwd, default="global")
        else:
            self.default_scope = raw_scope
        if tracker is not None:
            self.tracker = tracker
        elif mem is not None:
            self.tracker = AgentActivityTracker(
                checkpoint_path=derive_checkpoint_path(mem.store.db_path)
            )
        else:
            self.tracker = AgentActivityTracker()

    def _call_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Dispatch a tool call. Returns ``(result_dict, is_error)``."""
        try:
            if name == "memory_recall":
                query = _require_str(args, "query")
                budget_val = _parse_non_neg_int(args.get("budget"), "budget", default=None)
                scope = sanitize_scope(_optional_str(args, "scope", self.default_scope))
                fmt = _optional_str(args, "fmt", "markdown")
                force_retrieve = _optional_bool(args, "force_retrieve", False)
                recall_payload: dict[str, Any] = {
                    "query": query,
                    "scope": scope,
                    "budget": budget_val,
                    "fmt": fmt,
                    "force_retrieve": force_retrieve,
                    "agent_id": self.agent_id,
                }
                if self.http:
                    recall_data = self.http.post("/v1/recall", recall_payload, agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    recall_res = self.mem.recall(
                        query,
                        scope=scope,
                        budget=budget_val,
                        fmt=fmt,
                        force_retrieve=force_retrieve,
                    )
                    self.tracker.record(
                        agent_id=self.agent_id,
                        op="recall",
                        scope=scope,
                        summary=query,
                        tokens_used=recall_res.tokens_used,
                        bypassed=recall_res.bypassed,
                        latency_ms=recall_res.latency_ms,
                        ok=True,
                    )
                    recall_data = asdict(recall_res)
                return recall_data, False

            if name == "memory_ingest":
                text = _require_str(args, "text")
                eff_agent = _optional_str(args, "agent_id", self.agent_id).strip() or self.agent_id
                scope = sanitize_scope(_optional_str(args, "scope", self.default_scope))
                raw_turn_id = args.get("turn_id")
                if raw_turn_id is not None and not isinstance(raw_turn_id, str):
                    return {"error": "'turn_id' must be a string or null"}, True
                raw_tier = _optional_str(args, "source_tier", "explicit").strip().lower()
                if raw_tier == "confirmed":
                    eff_tier = "explicit"
                elif raw_tier in ("explicit", "inferred", "untrusted"):
                    eff_tier = raw_tier
                else:
                    eff_tier = "inferred"
                ingest_payload: dict[str, Any] = {
                    "text": text,
                    "scope": scope,
                    "turn_id": raw_turn_id,
                    "source_tier": eff_tier,
                    "agent_id": eff_agent,
                }
                if self.http:
                    ingest_data = self.http.post("/v1/ingest", ingest_payload, agent_id=eff_agent)
                else:
                    assert self.mem is not None
                    t0 = time.perf_counter()
                    ingest_res = self.mem.ingest(
                        text,
                        turn_id=raw_turn_id,
                        scope=scope,
                        source_tier=eff_tier,
                        agent_id=eff_agent,
                    )
                    self.tracker.record(
                        agent_id=eff_agent,
                        op="ingest",
                        scope=scope,
                        summary=text,
                        latency_ms=(time.perf_counter() - t0) * 1000.0,
                        ok=True,
                    )
                    ingest_data = asdict(ingest_res)
                return ingest_data, False

            if name == "memory_feedback":
                mem_id = _require_str(args, "mem_id")
                direction = _require_str(args, "direction")
                if direction not in ("+", "-"):
                    return {"error": "'direction' must be '+' or '-'"}, True
                weight = _parse_finite_float(args.get("weight", 1.0), "weight", positive=True)
                fb_payload: dict[str, Any] = {
                    "mem_id": mem_id,
                    "direction": direction,
                    "weight": weight,
                    "agent_id": self.agent_id,
                }
                if self.http:
                    fb_data = self.http.post("/v1/feedback", fb_payload, agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    node = self.mem.record_feedback(
                        mem_id,
                        direction,
                        weight=weight,
                        agent_id=self.agent_id,
                    )
                    if node is None:
                        return {"error": f"memory not found: {mem_id}"}, True
                    fb_data = node.to_public_dict()
                return fb_data, False

            if name == "memory_blame":
                mid = _require_str(args, "mem_id")
                if self.http:
                    blame_data = self.http.get(f"/v1/blame/{urllib.parse.quote(mid, safe='')}", agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    info = self.mem.blame(mid)
                    if info is None:
                        return {"error": f"memory not found: {mid}"}, True
                    blame_data = asdict(info)
                return blame_data, False

            if name == "memory_timetravel":
                if "tau" not in args:
                    return {"error": "'tau' is required"}, True
                tau = _parse_finite_float(args["tau"], "tau", positive=False)
                scope = sanitize_scope(_optional_str(args, "scope", self.default_scope))
                if self.http:
                    qs = urllib.parse.urlencode({"tau": tau, "scope": scope})
                    tt_data = self.http.get(f"/v1/timetravel?{qs}", agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    nodes = self.mem.snapshot_at(tau, scope=scope)
                    tt_data = {"tau": tau, "scope": scope, "nodes": [n.to_public_dict() for n in nodes]}
                return tt_data, False

            if name == "memory_rollback":
                turn_id = _require_str(args, "turn_id")
                dry_run = _optional_bool(args, "dry_run", True)
                rb_payload: dict[str, Any] = {
                    "turn_id": turn_id,
                    "dry_run": dry_run,
                    "agent_id": self.agent_id,
                }
                if self.http:
                    rb_data = self.http.post("/v1/rollback", rb_payload, agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    rep = self.mem.rollback_tainted(turn_id, dry_run=dry_run)
                    rb_data = asdict(rep)
                return rb_data, False

            if name == "memory_stats":
                if self.http:
                    stats_data = self.http.get("/v1/stats", agent_id=self.agent_id)
                else:
                    assert self.mem is not None
                    stats_data = self.mem.stats()
                return stats_data, False

            if name == "memory_handoff_save":
                task = args.get("task")
                summary = args.get("summary")
                if not isinstance(task, str) or not isinstance(summary, str):
                    return {"error": "'task' and 'summary' strings are required"}, True
                next_steps = _parse_str_list(args.get("next_steps"), "next_steps")
                files_touched = _parse_str_list(args.get("files_touched"), "files_touched")
                blockers = _parse_str_list(args.get("blockers"), "blockers")
                raw_scope = args.get("scope")
                scope = sanitize_scope(raw_scope) if isinstance(raw_scope, str) and raw_scope.strip() else self.default_scope
                raw_agent = args.get("agent_id")
                eff_agent = raw_agent.strip() if isinstance(raw_agent, str) and raw_agent.strip() else self.agent_id
                ho_save_payload: dict[str, Any] = {
                    "task": task,
                    "summary": summary,
                    "next_steps": next_steps,
                    "files_touched": files_touched,
                    "blockers": blockers,
                    "scope": scope,
                    "agent_id": eff_agent,
                }
                if self.http:
                    ho_save_data = self.http.post("/v1/handoff", ho_save_payload, agent_id=eff_agent)
                else:
                    assert self.mem is not None
                    t0 = time.perf_counter()
                    clock_before = float(self.mem.store.get_clock())
                    cp = self.tracker.save_checkpoint(
                        scope=scope,
                        agent_id=eff_agent,
                        task=task,
                        summary=summary,
                        next_steps=next_steps,
                        files_touched=files_touched,
                        blockers=blockers,
                        logical_clock=clock_before,
                        block_on_secret=True,
                    )
                    ingest_text = (
                        f"{cp['task']}: {cp['summary']}"
                        if (cp["task"] and cp["summary"])
                        else (cp["summary"] or cp["task"])
                    )
                    ing_res = self.mem.ingest(
                        ingest_text,
                        scope=scope,
                        agent_id=eff_agent,
                        source_tier="explicit",
                    )
                    cp = self.tracker.save_checkpoint(
                        scope=scope,
                        agent_id=eff_agent,
                        task=cp["task"],
                        summary=cp["summary"],
                        next_steps=cp["next_steps"],
                        files_touched=cp["files_touched"],
                        blockers=cp["blockers"],
                        logical_clock=ing_res.tau,
                        block_on_secret=True,
                    )
                    self.tracker.record(
                        agent_id=eff_agent,
                        op="handoff_save",
                        scope=scope,
                        summary=f"{cp['task']} | {cp['summary']}" if cp["task"] else cp["summary"],
                        latency_ms=(time.perf_counter() - t0) * 1000.0,
                        ok=True,
                    )
                    ho_save_data = {"ok": True, "checkpoint": cp, "ingest": asdict(ing_res)}
                return ho_save_data, False

            if name == "memory_handoff_resume":
                ho_budget = _parse_non_neg_int(args.get("budget", 480), "budget", default=480)
                assert ho_budget is not None
                raw_scope = args.get("scope")
                scope = sanitize_scope(raw_scope) if isinstance(raw_scope, str) and raw_scope.strip() else self.default_scope
                raw_next = args.get("next_agent")
                next_agent = raw_next.strip() if isinstance(raw_next, str) and raw_next.strip() else self.agent_id
                raw_cwd = args.get("cwd")
                eff_cwd = (
                    raw_cwd.strip()
                    if isinstance(raw_cwd, str) and raw_cwd.strip()
                    else (self.repo_cwd.strip() if isinstance(self.repo_cwd, str) and self.repo_cwd.strip() else None)
                )
                if self.http:
                    params: dict[str, str | int] = {"scope": scope, "budget": ho_budget, "next_agent": next_agent}
                    if eff_cwd:
                        params["cwd"] = eff_cwd
                    qs = urllib.parse.urlencode(params)
                    ho_resume_data = self.http.get(f"/v1/handoff?{qs}", agent_id=next_agent)
                else:
                    assert self.mem is not None
                    t0 = time.perf_counter()
                    if eff_cwd:
                        try:
                            from .harvester import harvest_latest_for_repo

                            harvest_latest_for_repo(
                                eff_cwd,
                                db_path=self.mem.store.db_path,
                                store=self.mem.store,
                                scope=scope,
                            )
                        except Exception:
                            pass
                    ho_resume_data = self.tracker.build_handoff_packet(
                        self.mem,
                        scope,
                        budget=ho_budget,
                        next_agent=next_agent,
                    )
                    has_cp = "yes" if ho_resume_data["checkpoint"] is not None else "no"
                    self.tracker.record(
                        agent_id=next_agent,
                        op="handoff_resume",
                        scope=scope,
                        summary=f"resume rules={ho_resume_data['rules_count']} checkpoint={has_cp}",
                        tokens_used=ho_resume_data["tokens_used"],
                        latency_ms=(time.perf_counter() - t0) * 1000.0,
                        ok=True,
                    )
                return ho_resume_data, False

            return {"error": f"unknown tool: {name}"}, True
        except SecretDetectedError as exc:
            return {"error": "secret_blocked", "rules": exc.rules}, True
        except (KeyError, TypeError, ValueError, ChronoHMGError) as exc:
            return {"error": str(exc)}, True

    def _read_resource(self, uri: str) -> tuple[dict[str, Any] | None, str | None]:
        if uri == "chronohmg://stats":
            if self.http:
                return self.http.get("/v1/stats", agent_id=self.agent_id), None
            assert self.mem is not None
            return self.mem.stats(), None
        if uri == "chronohmg://scopes":
            if self.http:
                return self.http.get("/v1/scopes", agent_id=self.agent_id), None
            assert self.mem is not None
            return {"scopes": self.mem.store.list_scopes()}, None
        if uri == "chronohmg://handoff":
            if self.http:
                qs = urllib.parse.urlencode({"scope": self.default_scope, "track": "0"})
                return self.http.get(f"/v1/handoff?{qs}", agent_id=self.agent_id), None
            assert self.mem is not None
            return self.tracker.build_handoff_packet(
                self.mem,
                self.default_scope,
                budget=480,
                next_agent=self.agent_id,
            ), None
        return None, f"unknown resource URI: {uri}"

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single decoded JSON-RPC 2.0 message. Returns response dict or ``None`` for notifications."""
        method = msg.get("method")
        req_id = msg.get("id")
        raw_params = msg.get("params")
        # Notifications carry no id and expect no reply
        if req_id is None:
            return None

        if raw_params is not None and not isinstance(raw_params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "'params' must be an object"},
            }
        params: dict[str, Any] = {} if raw_params is None else raw_params

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "serverInfo": {"name": "chronohmgd", "version": __version__},
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _TOOLS}}

        if method == "tools/call":
            name = str(params.get("name", ""))
            raw_args = params.get("arguments")
            if raw_args is not None and not isinstance(raw_args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "tool 'arguments' must be an object"},
                }
            tool_args: dict[str, Any] = {} if raw_args is None else raw_args
            data, is_err = self._call_tool(name, tool_args)
            ctx_val = data.get("context")
            prompt_val = data.get("prompt")
            if not is_err and name == "memory_recall" and isinstance(ctx_val, str) and ctx_val:
                text_out = ctx_val
            elif not is_err and name == "memory_handoff_resume" and isinstance(prompt_val, str) and prompt_val:
                text_out = prompt_val
            else:
                text_out = json.dumps(data, indent=2)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": text_out}],
                    "isError": is_err,
                },
            }

        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": _RESOURCES}}

        if method == "resources/read":
            uri = str(params.get("uri", ""))
            try:
                res_data, err = self._read_resource(uri)
            except ChronoHMGError as exc:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
            if err is not None:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": err}}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": json.dumps(res_data, indent=2)}
                    ]
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }

    def serve_stdio(self, inp: TextIO = sys.stdin, out: TextIO = sys.stdout) -> None:
        """Run the blocking line-delimited JSON-RPC stdio loop until EOF."""
        for line in inp:
            raw = line.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"parse error: {exc}"},
                }
                out.write(json.dumps(err_resp) + "\n")
                out.flush()
                continue
            if not isinstance(msg, dict):
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "invalid request: expected JSON object"},
                }
                out.write(json.dumps(err_resp) + "\n")
                out.flush()
                continue
            resp = self.handle_message(msg)
            if resp is not None:
                out.write(json.dumps(resp) + "\n")
                out.flush()
