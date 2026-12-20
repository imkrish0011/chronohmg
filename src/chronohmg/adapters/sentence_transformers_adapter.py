"""Optional local neural semantic embedder via ``sentence-transformers`` (supports cached offline models)."""

from __future__ import annotations

from typing import Any


class SentenceTransformersAdapter:
    """Local dense semantic embedder powered by ``sentence-transformers``.

    Works completely offline when the chosen model (for example ``BAAI/bge-m3`` or
    ``sentence-transformers/all-MiniLM-L6-v2``) is already present in the local
    HuggingFace cache. Install via ``pip install "chronohmg[st]"``.
    """

    def __init__(
        self,
        model_name: str = "BAAI/bge-m3",
        *,
        local_files_only: bool = True,
        device: str | None = None,
    ) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

        self.model_name = model_name
        kwargs: dict[str, Any] = {"local_files_only": local_files_only}
        if device is not None:
            kwargs["device"] = device
        self._model = SentenceTransformer(model_name, **kwargs)
        get_dim = getattr(self._model, "get_embedding_dimension", None) or self._model.get_sentence_embedding_dimension
        dim = get_dim()
        if dim is None:
            raise ValueError(f"Could not determine embedding dimension for {model_name!r}")
        self.dim = int(dim)
        self.model_id = f"st:{model_name}:{self.dim}"
        low = model_name.lower()
        self._query_prefix = (
            "Represent this sentence for searching relevant passages: "
            if ("bge-large" in low or "bge-base" in low or "bge-small" in low)
            else ""
        )

    def embed_doc(self, text: str) -> list[float]:
        """Embed a document/memory proposition into an L2-normalized float vector."""
        vec = self._model.encode(text, normalize_embeddings=True, show_progress_bar=False)
        return [float(x) for x in vec.tolist()]

    def embed_query(self, query: str) -> list[float]:
        """Embed a retrieval query into an L2-normalized float vector."""
        vec = self._model.encode(
            self._query_prefix + query, normalize_embeddings=True, show_progress_bar=False
        )
        return [float(x) for x in vec.tolist()]
