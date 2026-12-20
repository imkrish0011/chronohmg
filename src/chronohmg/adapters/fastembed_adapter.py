"""Optional local CPU ONNX semantic embedder via fastembed (no GPU, no API key)."""

from __future__ import annotations


class FastEmbedAdapter:
    """Asymmetric BGE/MiniLM local CPU embedder using fastembed."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dim: int = 384) -> None:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        self.model_name = model_name
        self.dim = dim
        self.model_id = f"fastembed:{model_name}:{dim}"
        self._query_prefix = "Represent this sentence for searching: " if "bge" in model_name.lower() else ""
        self._model = TextEmbedding(model_name=model_name)

    def embed_doc(self, text: str) -> list[float]:
        return next(self._model.embed([text])).tolist()

    def embed_query(self, query: str) -> list[float]:
        return next(self._model.embed([self._query_prefix + query])).tolist()
