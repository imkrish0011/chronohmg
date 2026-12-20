"""Zero-dependency OpenAI-compatible adapter using stdlib urllib (Ollama / Gemini / Groq / OpenAI)."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from ..models import CandidateDraft


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL", "http://127.0.0.1:11434/v1")).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "ollama")
        self.model = model or os.environ.get("LLM_MODEL", "qwen2.5:3b")
        self.timeout = timeout

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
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
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)

    def embed(self, text: str, embed_model: str) -> list[float]:
        data = self._post("/embeddings", {"model": embed_model, "input": text})
        return list(data["data"][0]["embedding"])


class OpenAICompatEmbedder:
    def __init__(self, client: OpenAICompatClient, embed_model: str = "nomic-embed-text", dim: int = 768) -> None:
        self.client = client
        self.embed_model = embed_model
        self.dim = dim
        self.model_id = f"openai_compat:{embed_model}:{dim}"

    def embed_doc(self, text: str) -> list[float]:
        return self.client.embed(text, self.embed_model)

    def embed_query(self, query: str) -> list[float]:
        return self.client.embed(query, self.embed_model)


class OpenAICompatExtractor:
    _SYS = (
        "Extract durable factual propositions from the user message as JSON: "
        '{"facts":[{"pi":"...","category":"Preference|Goal|Skill|Project|Constraint|Decision|Environment|Security|Personal",'
        '"concept_hub":"short_slug","slot_key":"dot.key or null","salience":0.85,"is_shift":false}]}. '
        "Return empty list for greetings, jokes, or pure trivia."
    )

    def __init__(self, client: OpenAICompatClient) -> None:
        self.client = client

    def extract(self, text: str, scope: str) -> list[CandidateDraft]:
        raw = self.client.chat_json(self._SYS, f"Scope: {scope}\nMessage: {text}")
        drafts: list[CandidateDraft] = []
        for item in raw.get("facts", []):
            pi = str(item.get("pi", "")).strip()
            if not pi:
                continue
            drafts.append(
                CandidateDraft(
                    pi=pi,
                    category=str(item.get("category", "Preference")),
                    concept_hub=item.get("concept_hub"),
                    slot_key=item.get("slot_key"),
                    salience=float(item.get("salience", 0.7)),
                    is_shift=bool(item.get("is_shift", False)),
                )
            )
        return drafts


class OpenAICompatConflictJudge:
    _SYS = (
        "Compare old and new facts about the same attribute. Return JSON: "
        '{"relation":"corroborate|contradict|replace|coexist"}.'
    )

    def __init__(self, client: OpenAICompatClient) -> None:
        self.client = client

    def classify(self, old_pi: str, new_pi: str, context: str) -> str:
        raw = self.client.chat_json(
            self._SYS, f"Old: {old_pi}\nNew: {new_pi}\nContext: {context}"
        )
        rel = str(raw.get("relation", "coexist")).lower()
        return rel if rel in ("corroborate", "contradict", "replace", "coexist") else "coexist"
