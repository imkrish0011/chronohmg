"""Zero-dependency conservative token estimator + optional tiktoken wrapper."""

from __future__ import annotations

import math
import re

_CHUNK_RE = re.compile(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]")


class HeuristicTokenCounter:
    """Zero-dependency conservative token counter (over-estimates ~5% to guard budget B)."""

    def count(self, text: str) -> int:
        """Estimate token count conservatively from word/punctuation chunks."""
        if not text:
            return 0
        chunks = _CHUNK_RE.findall(text)
        tok = 0
        for c in chunks:
            if len(c) <= 4:
                tok += 1
            else:
                tok += math.ceil(len(c) / 3.6)
        return max(1, tok)


class TiktokenCounter:
    """Optional exact tokenizer using tiktoken."""

    def __init__(self, encoding_name: str = "cl100k_base") -> None:
        import tiktoken  # type: ignore[import-not-found]

        self._enc = tiktoken.get_encoding(encoding_name)

    def count(self, text: str) -> int:
        """Return exact token count using the configured ``tiktoken`` encoding."""
        if not text:
            return 0
        return max(1, len(self._enc.encode(text)))
