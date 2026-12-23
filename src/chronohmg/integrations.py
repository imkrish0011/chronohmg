"""Zero-dependency duck-typed framework integrations for ChronoHMG.

No third-party packages are imported at module load time; adapters conform structurally
to LangChain ``BaseMemory``, LlamaIndex ``BaseMemory``, FastAPI dependency injection,
and a sync/async ``@remember_turns`` decorator.
"""

from __future__ import annotations

import inspect
from collections.abc import AsyncIterator, Callable, Iterator
from functools import wraps
from typing import Any, TypeVar

from .client import ChronoMemory
from .models import SecretDetectedError

_F = TypeVar("_F", bound=Callable[..., Any])


class LangChainMemoryAdapter:
    """Duck-typed LangChain ``BaseMemory`` adapter backed by :class:`ChronoMemory`."""

    def __init__(
        self,
        memory: ChronoMemory,
        *,
        user_id: str | None = None,
        scope: str | None = None,
        memory_key: str = "history",
        input_key: str = "input",
        output_key: str = "output",
        agent_id: str = "langchain",
        budget: int | None = None,
        save_output: bool = False,
    ) -> None:
        self._memory = memory
        self.user_id = user_id
        self.scope = scope
        self.memory_key = memory_key
        self.input_key = input_key
        self.output_key = output_key
        self.agent_id = agent_id
        self.budget = budget
        self.save_output = save_output

    @property
    def memory_variables(self) -> list[str]:
        """Return prompt variable names injected into chains."""
        return [self.memory_key]

    def load_memory_variables(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Retrieve CNE-gated context for ``inputs[self.input_key]`` (0 tokens on bypass)."""
        raw = inputs.get(self.input_key) or inputs.get("query") or inputs.get("question") or ""
        query = str(raw).strip()
        if not query:
            return {self.memory_key: ""}
        rec = self._memory.context(
            query,
            user_id=self.user_id,
            scope=self.scope,
            budget=self.budget,
        )
        return {self.memory_key: "" if rec.bypassed else rec.context}

    def save_context(self, inputs: dict[str, Any], outputs: dict[str, Any]) -> None:
        """Persist the latest user input (and optionally model output) into ChronoHMG."""
        user_text = str(inputs.get(self.input_key) or inputs.get("input") or "").strip()
        if user_text:
            self._memory.add(user_text, user_id=self.user_id, scope=self.scope, agent_id=self.agent_id)
        if self.save_output:
            out_text = str(outputs.get(self.output_key) or outputs.get("output") or "").strip()
            if out_text:
                self._memory.add(
                    out_text,
                    user_id=self.user_id,
                    scope=self.scope,
                    agent_id=self.agent_id,
                    source_tier="inferred",
                )

    def clear(self) -> None:
        """Soft-delete all active memories inside the adapter's bound scope."""
        self._memory.delete_all(user_id=self.user_id, scope=self.scope, confirm=True, agent_id=self.agent_id)


class LlamaIndexMemoryAdapter:
    """Duck-typed LlamaIndex chat memory adapter backed by :class:`ChronoMemory`."""

    def __init__(
        self,
        memory: ChronoMemory,
        *,
        user_id: str | None = None,
        scope: str | None = None,
        agent_id: str = "llamaindex",
        budget: int | None = None,
    ) -> None:
        self._memory = memory
        self.user_id = user_id
        self.scope = scope
        self.agent_id = agent_id
        self.budget = budget

    @staticmethod
    def _extract_msg_fields(message: Any) -> tuple[str, str]:
        if isinstance(message, str):
            return "user", message.strip()
        if isinstance(message, dict):
            return str(message.get("role", "user")).lower(), str(message.get("content", "")).strip()
        role = str(getattr(message, "role", "user")).lower()
        content = getattr(message, "content", "")
        return role, str(content).strip()

    def get(self, input: str | None = None, **_kwargs: Any) -> list[dict[str, str]]:
        """Return a memory context message list for ``input`` (empty when CNE bypasses)."""
        if input and input.strip():
            rec = self._memory.context(
                input.strip(),
                user_id=self.user_id,
                scope=self.scope,
                budget=self.budget,
            )
            if rec.bypassed or not rec.context.strip():
                return []
            return [{"role": "system", "content": rec.context}]
        return self.get_all()

    def get_all(self) -> list[dict[str, str]]:
        """Return all active scoped memory facts as role/content message dicts."""
        nodes = self._memory.get_all(user_id=self.user_id, scope=self.scope)
        return [{"role": "system", "content": f"[{n.category} | C={n.confidence:.2f}] {n.pi}"} for n in nodes]

    def put(self, message: Any) -> None:
        """Ingest a string, dict, or LlamaIndex ``ChatMessage``-like object into memory."""
        role, content = self._extract_msg_fields(message)
        if not content or role == "system":
            return
        tier = "explicit" if role == "user" else "inferred"
        self._memory.add(content, user_id=self.user_id, scope=self.scope, agent_id=self.agent_id, source_tier=tier)

    def set(self, messages: list[Any]) -> None:
        """Replace active scope contents with ``messages``."""
        self.reset()
        for msg in messages:
            self.put(msg)

    def reset(self) -> None:
        """Soft-delete all active memories in this adapter's scope."""
        self._memory.delete_all(user_id=self.user_id, scope=self.scope, confirm=True, agent_id=self.agent_id)


def make_fastapi_dependency(
    memory_or_factory: ChronoMemory | Callable[[], ChronoMemory],
    *,
    close_on_exit: bool | None = None,
) -> Callable[[], Iterator[ChronoMemory]]:
    """Create a FastAPI/Starlette-compatible ``Depends(...)`` generator yielding :class:`ChronoMemory`.

    When given a factory callable, each request gets a fresh instance closed after the
    response finishes; when given a shared instance, it stays open across requests.
    """
    is_factory = not isinstance(memory_or_factory, ChronoMemory)
    should_close = is_factory if close_on_exit is None else close_on_exit

    def _dependency() -> Iterator[ChronoMemory]:
        if isinstance(memory_or_factory, ChronoMemory):
            client = memory_or_factory
        else:
            client = memory_or_factory()
        try:
            yield client
        finally:
            if should_close:
                client.close()

    return _dependency


def make_async_fastapi_dependency(
    factory_or_client: Any,
    *,
    close_on_exit: bool | None = None,
) -> Callable[[], AsyncIterator[Any]]:
    """Create an async FastAPI ``Depends(...)`` generator for :class:`AsyncChronoMemory`."""
    is_factory = callable(factory_or_client)
    should_close = is_factory if close_on_exit is None else close_on_exit

    async def _dependency() -> AsyncIterator[Any]:
        client = factory_or_client() if is_factory else factory_or_client
        if inspect.isawaitable(client):
            client = await client
        try:
            yield client
        finally:
            if should_close and hasattr(client, "close"):
                res = client.close()
                if inspect.isawaitable(res):
                    await res

    return _dependency


def _resolve_bound_arg(func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any], name: str | None) -> str | None:
    if not name:
        return None
    try:
        sig = inspect.signature(func)
        bound = sig.bind_partial(*args, **kwargs)
        val = bound.arguments.get(name)
        return str(val) if isinstance(val, str) else None
    except (TypeError, ValueError):
        val = kwargs.get(name)
        return str(val) if isinstance(val, str) else None


def remember_turns(
    memory: ChronoMemory,
    *,
    user_id: str | None = None,
    scope: str | None = None,
    agent_id: str = "decorator",
    query_arg: str = "prompt",
    inject_kwarg: str | None = None,
    capture_output: bool = False,
    ignore_secrets: bool = False,
) -> Callable[[_F], _F]:
    """Decorator that injects relevant memory context and records turns for sync or async functions.

    Args:
        memory: Target :class:`ChronoMemory` instance.
        user_id: Optional static user identifier for namespace isolation.
        scope: Optional explicit scope override.
        agent_id: Agent identifier recorded in provenance.
        query_arg: Parameter name carrying the user prompt text.
        inject_kwarg: Optional keyword parameter to receive CNE-gated context string.
        capture_output: Also ingest string return values as ``inferred`` memories.
        ignore_secrets: When ``True``, suppress :class:`SecretDetectedError` during write-back.
    """

    def _decorator(func: _F) -> _F:
        def _record(prompt_text: str | None, output_val: Any) -> None:
            try:
                if prompt_text and prompt_text.strip():
                    memory.add(prompt_text, user_id=user_id, scope=scope, agent_id=agent_id, source_tier="explicit")
                if capture_output and isinstance(output_val, str) and output_val.strip():
                    memory.add(output_val, user_id=user_id, scope=scope, agent_id=agent_id, source_tier="inferred")
            except SecretDetectedError:
                if not ignore_secrets:
                    raise

        if inspect.iscoroutinefunction(func):
            @wraps(func)
            async def _async_wrapper(*args: Any, **kwargs: Any) -> Any:
                prompt_text = _resolve_bound_arg(func, args, kwargs, query_arg)
                if inject_kwarg and inject_kwarg not in kwargs and prompt_text:
                    rec = memory.context(prompt_text, user_id=user_id, scope=scope)
                    kwargs[inject_kwarg] = "" if rec.bypassed else rec.context
                result = await func(*args, **kwargs)
                _record(prompt_text, result)
                return result

            return _async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def _sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            prompt_text = _resolve_bound_arg(func, args, kwargs, query_arg)
            if inject_kwarg and inject_kwarg not in kwargs and prompt_text:
                rec = memory.context(prompt_text, user_id=user_id, scope=scope)
                kwargs[inject_kwarg] = "" if rec.bypassed else rec.context
            result = func(*args, **kwargs)
            _record(prompt_text, result)
            return result

        return _sync_wrapper  # type: ignore[return-value]

    return _decorator
