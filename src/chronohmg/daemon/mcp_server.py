"""Zero-dependency MCP (Model Context Protocol) JSON-RPC 2.0 stdio server.

Allows Claude Desktop, Cursor, Google Antigravity, OpenCode, VS Code, or any
MCP-compatible client to share one self-evolving ChronoHMG brain across tools.
Supports both **HTTP daemon proxy mode** (talking to a running ``chronohmgd serve``
so dashboard metrics update live) and **embedded SQLite WAL mode**.
"""

from __future__ import annotations

from dataclasses import asdict
import json
import logging
import math
import sys
from typing import Any, TextIO
import urllib.error
import urllib.parse
import urllib.request

from .. import __version__
from ..models import ChronoHMGError, SecretDetectedError
from ..mos import MemoryOS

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
                    "enum": ["explicit", "confirmed", "inferred", "untrusted"],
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
]


class _HTTPBackend:
    """Minimal stdlib HTTP client forwarding MCP tool calls to a running ``chronohmgd serve``."""

    def __init__(self, base_url: str, auth_token: str | None = None, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_token = auth_token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.auth_token:
            h["Authorization"] = f"Bearer {self.auth_token}"
        return h

    def get(self, path: str) -> dict[str, Any]:
        """Perform an authenticated GET request and decode JSON."""
        req = urllib.request.Request(f"{self.base_url}{path}", headers=self._headers(), method="GET")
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

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Perform an authenticated POST JSON request and decode JSON."""
        data = json.dumps(payload, allow_nan=False).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=self._headers(), method="POST")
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


class MCPServer:
    """Line-delimited JSON-RPC 2.0 MCP server backed by either HTTP daemon or embedded :class:`MemoryOS`."""

    def __init__(
        self,
        *,
        mem: MemoryOS | None = None,
        daemon_url: str | None = None,
        auth_token: str | None = None,
        default_scope: str = "global",
    ) -> None:
        if mem is None and daemon_url is None:
            raise ValueError("MCPServer requires either 'mem' or 'daemon_url'.")
        self.mem = mem
        self.http = _HTTPBackend(daemon_url, auth_token=auth_token) if daemon_url else None
        self.default_scope = default_scope

    def _call_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Dispatch a tool call. Returns ``(result_dict, is_error)``."""
        try:
            if name == "memory_recall":
                raw_budget = args.get("budget")
                if raw_budget is None:
                    budget_val: int | None = None
                elif isinstance(raw_budget, bool):
                    return {"error": "'budget' must be an integer >= 0"}, True
                else:
                    budget_val = int(raw_budget)
                    if budget_val < 0:
                        return {"error": "'budget' must be >= 0"}, True
                payload = {
                    "query": str(args["query"]),
                    "scope": str(args.get("scope", self.default_scope)),
                    "budget": budget_val,
                    "fmt": str(args.get("fmt", "markdown")),
                    "force_retrieve": bool(args.get("force_retrieve", False)),
                }
                if self.http:
                    data = self.http.post("/v1/recall", payload)
                else:
                    assert self.mem is not None
                    res = self.mem.recall(
                        payload["query"],
                        scope=payload["scope"],
                        budget=budget_val,
                        fmt=payload["fmt"],
                        force_retrieve=payload["force_retrieve"],
                    )
                    data = asdict(res)
                return data, False

            if name == "memory_ingest":
                payload = {
                    "text": str(args["text"]),
                    "scope": str(args.get("scope", self.default_scope)),
                    "turn_id": args.get("turn_id"),
                    "source_tier": str(args.get("source_tier", "explicit")),
                    "agent_id": str(args.get("agent_id", "mcp")),
                }
                if self.http:
                    data = self.http.post("/v1/ingest", payload)
                else:
                    assert self.mem is not None
                    res = self.mem.ingest(
                        payload["text"],
                        turn_id=payload["turn_id"],
                        scope=payload["scope"],
                        source_tier=payload["source_tier"],
                        agent_id=payload["agent_id"],
                    )
                    data = asdict(res)
                return data, False

            if name == "memory_feedback":
                raw_weight = args.get("weight", 1.0)
                if isinstance(raw_weight, bool):
                    return {"error": "'weight' must be a finite number > 0"}, True
                weight = float(raw_weight)
                if not math.isfinite(weight) or weight <= 0.0:
                    return {"error": "'weight' must be a finite number > 0"}, True
                payload = {
                    "mem_id": str(args["mem_id"]),
                    "direction": str(args["direction"]),
                    "weight": weight,
                }
                if self.http:
                    data = self.http.post("/v1/feedback", payload)
                else:
                    assert self.mem is not None
                    node = self.mem.record_feedback(
                        payload["mem_id"], payload["direction"], weight=payload["weight"]
                    )
                    if node is None:
                        return {"error": f"memory not found: {payload['mem_id']}"}, True
                    data = node.to_public_dict()
                return data, False

            if name == "memory_blame":
                mid = str(args["mem_id"])
                if self.http:
                    data = self.http.get(f"/v1/blame/{urllib.parse.quote(mid, safe='')}")
                else:
                    assert self.mem is not None
                    info = self.mem.blame(mid)
                    if info is None:
                        return {"error": f"memory not found: {mid}"}, True
                    data = asdict(info)
                return data, False

            if name == "memory_timetravel":
                raw_tau = args["tau"]
                if isinstance(raw_tau, bool):
                    return {"error": "'tau' must be a finite number"}, True
                tau = float(raw_tau)
                if not math.isfinite(tau):
                    return {"error": "'tau' must be a finite number"}, True
                scope = str(args.get("scope", self.default_scope))
                if self.http:
                    qs = urllib.parse.urlencode({"tau": tau, "scope": scope})
                    data = self.http.get(f"/v1/timetravel?{qs}")
                else:
                    assert self.mem is not None
                    nodes = self.mem.snapshot_at(tau, scope=scope)
                    data = {"tau": tau, "scope": scope, "nodes": [n.to_public_dict() for n in nodes]}
                return data, False

            if name == "memory_rollback":
                payload = {
                    "turn_id": str(args["turn_id"]),
                    "dry_run": bool(args.get("dry_run", True)),
                }
                if self.http:
                    data = self.http.post("/v1/rollback", payload)
                else:
                    assert self.mem is not None
                    rep = self.mem.rollback_tainted(payload["turn_id"], dry_run=payload["dry_run"])
                    data = asdict(rep)
                return data, False

            if name == "memory_stats":
                if self.http:
                    data = self.http.get("/v1/stats")
                else:
                    assert self.mem is not None
                    data = self.mem.stats()
                return data, False

            return {"error": f"unknown tool: {name}"}, True
        except SecretDetectedError as exc:
            return {"error": "secret_blocked", "rules": exc.rules}, True
        except (KeyError, TypeError, ValueError, ChronoHMGError) as exc:
            return {"error": str(exc)}, True

    def _read_resource(self, uri: str) -> tuple[dict[str, Any] | None, str | None]:
        if uri == "chronohmg://stats":
            if self.http:
                return self.http.get("/v1/stats"), None
            assert self.mem is not None
            return self.mem.stats(), None
        if uri == "chronohmg://scopes":
            if self.http:
                return self.http.get("/v1/scopes"), None
            assert self.mem is not None
            return {"scopes": self.mem.store.list_scopes()}, None
        return None, f"unknown resource URI: {uri}"

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single decoded JSON-RPC 2.0 message. Returns response dict or ``None`` for notifications."""
        method = msg.get("method")
        req_id = msg.get("id")
        raw_params = msg.get("params")
        params = {} if raw_params is None else raw_params

        # Notifications carry no id and expect no reply
        if req_id is None:
            return None

        if not isinstance(params, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "'params' must be an object"},
            }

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
            if raw_args is None:
                raw_args = {}
            if not isinstance(raw_args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "tool 'arguments' must be an object"},
                }
            data, is_err = self._call_tool(name, raw_args)
            text_out = data.get("context") if (not is_err and name == "memory_recall" and data.get("context")) else json.dumps(data, indent=2)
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
                data, err = self._read_resource(uri)
            except ChronoHMGError as exc:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
            if err is not None:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": err}}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "contents": [
                        {"uri": uri, "mimeType": "application/json", "text": json.dumps(data, indent=2)}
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
