"""Optional local CPU ONNX semantic embedder via ``fastembed`` (no GPU or API key required)."""

from __future__ import annotations


class FastEmbedAdapter:
    """Asymmetric BGE/MiniLM local CPU embedder powered by ``fastembed``.

    Install the optional extra with ``pip install "chronohmg[embed]"``.
    For BGE models, query strings automatically receive the recommended
    retrieval instruction prefix.
    """

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5", dim: int = 384) -> None:
        from fastembed import TextEmbedding  # type: ignore[import-not-found]

        self.model_name = model_name
        self.dim = dim
        self.model_id = f"fastembed:{model_name}:{dim}"
        self._query_prefix = "Represent this sentence for searching: " if "bge" in model_name.lower() else ""
        self._model = TextEmbedding(model_name=model_name)

    def embed_doc(self, text: str) -> list[float]:
        """Embed a document/memory proposition into a vector of length ``self.dim``."""
        vec = list(next(self._model.embed([text])).tolist())
        if len(vec) != self.dim:
            raise ValueError(f"Expected embedding dim {self.dim} from {self.model_name}, got {len(vec)}")
        return vec

    def embed_query(self, query: str) -> list[float]:
        """Embed a search query (with BGE instruction prefix when applicable)."""
        vec = list(next(self._model.embed([self._query_prefix + query])).tolist())
        if len(vec) != self.dim:
            raise ValueError(f"Expected embedding dim {self.dim} from {self.model_name}, got {len(vec)}")
        return vec
