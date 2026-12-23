"""Zero-dependency OpenAI-compatible adapter using stdlib ``urllib``.

Supports local **Ollama**, **Gemini** OpenAI-compat endpoints, **Groq**,
**OpenRouter**, **vLLM**, and **OpenAI** without installing third-party SDKs.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from ..models import CandidateDraft, ChronoHMGError

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _strip_json_fence(content: str) -> str:
    """Remove optional ```json ... ``` markdown fences around LLM JSON output."""
    m = _FENCE_RE.match(content)
    return m.group(1).strip() if m else content.strip()


class OpenAICompatClient:
    """Minimal HTTP JSON client for any OpenAI-compatible ``/v1`` endpoint.

    Environment fallbacks:
        - ``LLM_BASE_URL`` (default: ``http://127.0.0.1:11434/v1`` for Ollama)
        - ``LLM_API_KEY`` (default: ``ollama``)
        - ``LLM_MODEL`` (default: ``qwen2.5:3b``)
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL", "http://127.0.0.1:11434/v1")).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "ollama")
        self.model = model or os.environ.get("LLM_MODEL", "qwen2.5:3b")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.backoff_seconds = max(0.0, backoff_seconds)

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(f"{self.base_url}{path}", data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    parsed = json.loads(raw)
                    if not isinstance(parsed, dict):
                        raise ChronoHMGError(f"LLM endpoint returned non-object JSON on {path}")
                    return parsed
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in _RETRYABLE_STATUSES and attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    continue
                raise ChronoHMGError(f"LLM endpoint HTTP {exc.code} on {path}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(self.backoff_seconds * (2**attempt))
                    continue
                raise ChronoHMGError(f"LLM endpoint request failed on {path}: {exc}") from exc
            except json.JSONDecodeError as exc:
                raise ChronoHMGError(f"LLM endpoint returned invalid JSON on {path}: {exc}") from exc
        raise ChronoHMGError(f"LLM endpoint request exhausted retries on {path}: {last_exc}")

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
        """Call ``/chat/completions`` expecting a JSON object response.

        Automatically strips markdown code fences if a provider wraps the JSON.
        Raises :class:`ChronoHMGError` on transport errors or malformed JSON.
        """
        data = self._post(
            "/chat/completions",
            {
                "model": self.model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "response_format": {"type": "json_object"},
            },
        )
        try:
            content = str(data["choices"][0]["message"]["content"])
            parsed = json.loads(_strip_json_fence(content))
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ChronoHMGError(f"Failed to parse structured JSON from LLM response: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ChronoHMGError(f"Expected JSON object from LLM response, got {type(parsed).__name__}")
        return parsed

    def embed(self, text: str, embed_model: str) -> list[float]:
        """Call ``/embeddings`` and return the float vector for ``text``."""
        data = self._post("/embeddings", {"model": embed_model, "input": text})
        try:
            return [float(x) for x in data["data"][0]["embedding"]]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ChronoHMGError(f"Failed to parse embedding vector from response: {exc}") from exc


class OpenAICompatEmbedder:
    """Adapter satisfying :class:`chronohmg.protocols.Embedder` via ``/embeddings``."""

    def __init__(self, client: OpenAICompatClient, embed_model: str = "nomic-embed-text", dim: int = 768) -> None:
        self.client = client
        self.embed_model = embed_model
        self.dim = dim
        self.model_id = f"openai_compat:{embed_model}:{dim}"

    def _checked_embed(self, text: str) -> list[float]:
        vec = self.client.embed(text, self.embed_model)
        if len(vec) != self.dim:
            raise ChronoHMGError(f"Expected embedding dim {self.dim} from {self.embed_model}, got {len(vec)}")
        return vec

    def embed_doc(self, text: str) -> list[float]:
        """Embed a memory proposition via the configured OpenAI-compatible client."""
        return self._checked_embed(text)

    def embed_query(self, query: str) -> list[float]:
        """Embed a search query via the configured OpenAI-compatible client."""
        return self._checked_embed(query)


class OpenAICompatExtractor:
    """LLM-backed proposition extractor satisfying :class:`chronohmg.protocols.Extractor`."""

    _SYS = (
        "Extract durable factual propositions from the user message as JSON: "
        '{"facts":[{"pi":"...","category":"Preference|Goal|Skill|Project|Constraint|Decision|Environment|Security|Personal",'
        '"concept_hub":"short_slug","slot_key":"dot.key or null","salience":0.85,"is_shift":false}]}. '
        "Return empty list for greetings, jokes, or pure trivia."
    )

    def __init__(self, client: OpenAICompatClient) -> None:
        self.client = client

    def extract(self, text: str, scope: str) -> list[CandidateDraft]:
        """Extract durable :class:`CandidateDraft` objects from a conversation turn."""
        raw = self.client.chat_json(self._SYS, f"Scope: {scope}\nMessage: {text}")
        facts = raw.get("facts", [])
        if not isinstance(facts, list):
            raise ChronoHMGError("Extractor JSON field 'facts' must be a list")
        drafts: list[CandidateDraft] = []
        for item in facts:
            if not isinstance(item, dict):
                continue
            pi = str(item.get("pi", "")).strip()
            if not pi:
                continue
            try:
                sal = max(0.0, min(1.0, float(item.get("salience", 0.7))))
            except (TypeError, ValueError):
                sal = 0.7
            drafts.append(
                CandidateDraft(
                    pi=pi,
                    category=str(item.get("category", "Preference")),
                    concept_hub=item.get("concept_hub"),
                    slot_key=item.get("slot_key"),
                    salience=sal,
                    is_shift=bool(item.get("is_shift", False)),
                )
            )
        return drafts


class OpenAICompatConflictJudge:
    """LLM-backed semantic conflict classifier satisfying :class:`chronohmg.protocols.ConflictJudge`."""

    _SYS = (
        "Compare old and new facts about the same attribute. Return JSON: "
        '{"relation":"corroborate|contradict|replace|coexist"}.'
    )

    def __init__(self, client: OpenAICompatClient) -> None:
        self.client = client

    def classify(self, old_pi: str, new_pi: str, context: str) -> str:
        """Return one of ``corroborate``, ``contradict``, ``replace``, or ``coexist``."""
        raw = self.client.chat_json(
            self._SYS, f"Old: {old_pi}\nNew: {new_pi}\nContext: {context}"
        )
        rel = str(raw.get("relation", "coexist")).strip().lower()
        return rel if rel in ("corroborate", "contradict", "replace", "coexist") else "coexist"
