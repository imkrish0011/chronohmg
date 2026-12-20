"""Optional pluggable adapters for ChronoHMG (FastEmbed, SentenceTransformers & OpenAI-compat LLMs)."""

from .fastembed_adapter import FastEmbedAdapter
from .openai_compat import OpenAICompatClient, OpenAICompatConflictJudge, OpenAICompatEmbedder, OpenAICompatExtractor
from .sentence_transformers_adapter import SentenceTransformersAdapter

__all__ = [
    "FastEmbedAdapter",
    "SentenceTransformersAdapter",
    "OpenAICompatClient",
    "OpenAICompatEmbedder",
    "OpenAICompatExtractor",
    "OpenAICompatConflictJudge",
]
