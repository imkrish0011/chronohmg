"""Self-editing agent tool schemas (OpenAI / Anthropic), safe dispatcher, and ``MemorySession``.

Gives LLM agents MemGPT/Letta-style runtime memory tools backed by ChronoHMG's
Beta confidence, CNE zero-token bypass, secret shield, and surgical rollback.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .models import ChronoHMGError, SecretDetectedError

if TYPE_CHECKING:
    from .client import ChronoMemory

_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "memory_search",
        "description": (
            "Search ChronoHMG long-term memory for user preferences, project rules, and prior decisions. "
            "Automatically skips general/math questions at 0 prompt tokens."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language search query."},
                "limit": {"type": "integer", "description": "Max hits to return (default 6)."},
                "force": {"type": "boolean", "description": "Bypass the CNE zero-token gate if true."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_save",
        "description": (
            "Save a durable fact, user preference, or repository rule into ChronoHMG. "
            "Secrets are blocked automatically before persistence."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Fact, rule, or decision to store."},
                "source_tier": {
                    "type": "string",
                    "enum": ["explicit", "confirmed", "inferred", "untrusted"],
                    "description": "Trust tier controlling initial Beta prior and replacement authority.",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "memory_update",
        "description": "Replace an existing memory node with an updated fact while keeping full Replaces lineage.",
        "parameters": {
            "type": "object",
            "properties": {
                "mem_id": {"type": "string", "description": "ID of the memory node to supersede."},
                "text": {"type": "string", "description": "Updated proposition text."},
                "category": {"type": "string", "description": "Optional category override."},
            },
            "required": ["mem_id", "text"],
        },
    },
    {
        "name": "memory_forget",
        "description": "Soft-delete a memory node so it is excluded from active recall.",
        "parameters": {
            "type": "object",
            "properties": {
                "mem_id": {"type": "string", "description": "ID of the memory node to forget."},
                "reason": {"type": "string", "description": "Optional audit reason."},
            },
            "required": ["mem_id"],
        },
    },
    {
        "name": "memory_feedback",
        "description": "Reinforce (+) or contradict (-) a memory node's Beta confidence.",
        "parameters": {
            "type": "object",
            "properties": {
                "mem_id": {"type": "string", "description": "Target memory ID."},
                "direction": {"type": "string", "enum": ["+", "-"], "description": "Evidence sign."},
                "weight": {"type": "number", "description": "Evidence weight > 0 (default 1.0)."},
            },
            "required": ["mem_id", "direction"],
        },
    },
    {
        "name": "memory_history",
        "description": "Inspect provenance, Beta evidence deltas, and replacement chain for a memory ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "mem_id": {"type": "string", "description": "Target memory ID."},
            },
            "required": ["mem_id"],
        },
    },
    {
        "name": "memory_undo_turn",
        "description": "Surgically preview or roll back all memory changes caused by a bad turn ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "turn_id": {"type": "string", "description": "Turn identifier to purge."},
                "dry_run": {"type": "boolean", "description": "Preview only when true (default true)."},
            },
            "required": ["turn_id"],
        },
    },
    {
        "name": "memory_stats",
        "description": "Return hot/cold tier counts, scope summaries, and CNE zero-token bypass rate.",
        "parameters": {"type": "object", "properties": {}},
    },
]


def build_tool_schemas(fmt: str = "openai") -> list[dict[str, Any]]:
    """Return function-calling tool schemas for ChronoHMG self-editing agent loops.

    Args:
        fmt: Schema dialect — ``"openai"`` (Chat Completions / OpenAI-compat / Ollama / Groq / Gemini)
            or ``"anthropic"`` (Claude Messages API ``input_schema``).

    Returns:
        List of JSON-serializable tool schema dictionaries.
    """
    mode = fmt.strip().lower()
    if mode == "openai":
        return [
            {
                "type": "function",
                "function": {
                    "name": spec["name"],
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                },
            }
            for spec in _TOOL_SPECS
        ]
    if mode == "anthropic":
        return [
            {
                "name": spec["name"],
                "description": spec["description"],
                "input_schema": spec["parameters"],
            }
            for spec in _TOOL_SPECS
        ]
    raise ValueError(f"Unsupported tool schema format {fmt!r}; use 'openai' or 'anthropic'")


def dispatch_tool(
    memory: ChronoMemory,
    name: str,
    arguments: dict[str, Any] | str | None,
    *,
    user_id: str | None = None,
    scope: str | None = None,
    agent_id: str = "agent",
) -> dict[str, Any]:
    """Safely execute a ChronoHMG tool call from an LLM function-calling loop.

    Accepts either a Python dict or a raw JSON string for ``arguments`` and converts
    validation/security errors into structured JSON dicts instead of crashing the loop.

    Args:
        memory: Target :class:`ChronoMemory` instance.
        name: Tool name (e.g. ``"memory_search"``, ``"memory_save"``).
        arguments: Parsed argument mapping or JSON-encoded string.
        user_id: Optional tenant scope override.
        scope: Optional explicit namespace scope override.
        agent_id: Caller identity recorded in audit events.

    Returns:
        JSON-serializable result dictionary containing ``"ok"`` and tool payload or ``"error"``.
    """
    if arguments is None:
        args: dict[str, Any] = {}
    elif isinstance(arguments, str):
        try:
            parsed = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"invalid_json_arguments: {exc}"}
        if not isinstance(parsed, dict):
            return {"ok": False, "error": "arguments must decode to a JSON object"}
        args = parsed
    elif isinstance(arguments, dict):
        args = arguments
    else:
        return {"ok": False, "error": f"unsupported arguments type: {type(arguments).__name__}"}

    try:
        if name == "memory_search":
            hits = memory.search(
                str(args["query"]),
                user_id=user_id,
                scope=scope,
                limit=int(args.get("limit", 6)),
                force=bool(args.get("force", False)),
            )
            return {
                "ok": True,
                "count": len(hits),
                "hits": [h.to_dict() for h in hits],
            }

        if name == "memory_save":
            res = memory.add(
                str(args["text"]),
                user_id=user_id,
                scope=scope,
                agent_id=agent_id,
                source_tier=str(args.get("source_tier", "explicit")),
            )
            return {
                "ok": True,
                "turn_id": res.turn_id,
                "actions": [
                    {
                        "status": a.status,
                        "mem_id": a.mem_id,
                        "confidence": a.confidence,
                        "reason": a.reason,
                    }
                    for a in res.actions
                ],
            }

        if name == "memory_update":
            act = memory.update(
                str(args["mem_id"]),
                str(args["text"]),
                category=str(args["category"]) if args.get("category") else None,
                agent_id=agent_id,
            )
            return {
                "ok": True,
                "status": act.status,
                "mem_id": act.mem_id,
                "replaced_id": act.replaced_id,
                "confidence": act.confidence,
            }

        if name == "memory_forget":
            removed = memory.delete(
                str(args["mem_id"]),
                agent_id=agent_id,
                reason=str(args.get("reason", "agent_deleted")),
            )
            return {"ok": removed, "mem_id": str(args["mem_id"])}

        if name == "memory_feedback":
            node = memory.feedback(
                str(args["mem_id"]),
                str(args["direction"]),
                weight=float(args.get("weight", 1.0)),
                agent_id=agent_id,
            )
            if node is None:
                return {"ok": False, "error": f"memory not found: {args['mem_id']}"}
            return {"ok": True, "mem_id": node.id, "confidence": round(node.confidence, 4)}

        if name == "memory_history":
            info = memory.history(str(args["mem_id"]))
            if info is None:
                return {"ok": False, "error": f"memory not found: {args['mem_id']}"}
            return {
                "ok": True,
                "node": info.node,
                "evidence_log": info.evidence_log,
                "replaces_chain": info.replaces_chain,
            }

        if name == "memory_undo_turn":
            rep = memory.undo_turn(str(args["turn_id"]), dry_run=bool(args.get("dry_run", True)))
            return {
                "ok": True,
                "turn_id": rep.turn_id,
                "dry_run": bool(args.get("dry_run", True)),
                "purged": rep.purged,
                "restored": rep.restored,
            }

        if name == "memory_stats":
            return {"ok": True, "stats": memory.stats()}

        return {"ok": False, "error": f"unknown tool: {name}"}
    except SecretDetectedError as exc:
        return {"ok": False, "error": "secret_blocked", "rules": exc.rules}
    except (KeyError, TypeError, ValueError, ChronoHMGError) as exc:
        return {"ok": False, "error": str(exc)}


class MemorySession:
    """Stateful multi-turn conversation helper wired to a :class:`ChronoMemory` instance."""

    def __init__(
        self,
        memory: ChronoMemory,
        *,
        user_id: str | None = None,
        scope: str | None = None,
        session_id: str | None = None,
        agent_id: str = "session",
        auto_remember: bool = True,
        budget: int | None = None,
    ) -> None:
        self.memory = memory
        self.user_id = user_id
        self.scope = scope
        self.session_id = session_id
        self.agent_id = agent_id
        self.auto_remember = auto_remember
        self.budget = budget
        self.turn_index = 0
        self.messages: list[dict[str, str]] = []

    def _next_turn_id(self) -> str:
        self.turn_index += 1
        prefix = f"{self.session_id}:" if self.session_id else ""
        return f"{prefix}t{self.turn_index}"

    def remember(self, text: str, *, source_tier: str = "explicit") -> Any:
        """Persist a fact or preference within this session's isolated scope."""
        return self.memory.add(
            text,
            user_id=self.user_id,
            scope=self.scope,
            session_id=self.session_id if self.scope is None and self.user_id is None else None,
            agent_id=self.agent_id,
            source_tier=source_tier,
            turn_id=self._next_turn_id(),
        )

    def prepare_messages(
        self,
        user_message: str,
        *,
        system_prompt: str | None = None,
    ) -> list[dict[str, str]]:
        """Build an OpenAI-style messages list with CNE-gated memory injected only when needed."""
        base: list[dict[str, str]] = []
        if system_prompt:
            base.append({"role": "system", "content": system_prompt})
        base.extend(self.messages)
        base.append({"role": "user", "content": user_message})
        return self.memory.inject(
            base,
            query=user_message,
            user_id=self.user_id,
            scope=self.scope,
            budget=self.budget,
        )

    def run(
        self,
        user_message: str,
        llm_fn: Callable[[list[dict[str, str]]], str],
        *,
        system_prompt: str | None = None,
        source_tier: str = "explicit",
    ) -> str:
        """Run one complete turn: recall -> inject -> call ``llm_fn`` -> optionally remember."""
        prompt_msgs = self.prepare_messages(user_message, system_prompt=system_prompt)
        reply = llm_fn(prompt_msgs)
        self.messages.append({"role": "user", "content": user_message})
        self.messages.append({"role": "assistant", "content": reply})
        if self.auto_remember:
            self.remember(user_message, source_tier=source_tier)
        return reply
