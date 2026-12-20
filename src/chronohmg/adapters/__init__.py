"""Optional pluggable adapters for ChronoHMG (FastEmbed ONNX CPU & stdlib OpenAI-compatible LLMs)."""

from .fastembed_adapter import FastEmbedAdapter
from .openai_compat import OpenAICompatClient, OpenAICompatConflictJudge, OpenAICompatEmbedder, OpenAICompatExtractor

__all__ = [
    "FastEmbedAdapter",
    "OpenAICompatClient",
    "OpenAICompatEmbedder",
    "OpenAICompatExtractor",
    "OpenAICompatConflictJudge",
]
