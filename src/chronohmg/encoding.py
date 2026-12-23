"""Canonical text normalization, tag validation, ID hashing, and binary vector BLOB packing."""

from __future__ import annotations

import hashlib
import math
import operator
import re
import struct
import unicodedata

from .models import CORE_CATEGORIES

_SUMPROD = getattr(math, "sumprod", None)

SCOPE_RE = re.compile(
    r"^(global|personal|work|college|repo:[a-z0-9._-]+(:[a-z0-9._-]+)?|[a-z0-9_-]+:[a-z0-9._-]+)$"
)
SLOT_RE = re.compile(r"^[a-z0-9_-]+(\.[a-z0-9_-]+){0,3}$")


def normalize_proposition(text: str, max_chars: int = 512) -> str:
    """Deterministic 6-step NFC text normalizer keeping original display casing."""
    s = unicodedata.normalize("NFC", text)
    s = s.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    # Strip markdown ticks/stars/tildes and boundary underscores, preserving snake_case identifiers
    s = re.sub(r"[`*~]+|(?<!\w)_+|_+(?!\w)", "", s)
    s = s.replace("\u2019", "'").replace("\u2018", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_chars]


def normalize_scope(scope: str | None) -> str:
    """Normalize a namespace scope tag (defaults to ``'global'``, max 64 chars)."""
    if not scope or not scope.strip():
        return "global"
    s = scope.strip().lower().replace(" ", "-")
    if not SCOPE_RE.match(s):
        cleaned = re.sub(r"[^a-z0-9._:-]+", "-", s).strip("-:")
        if not cleaned:
            return "global"
        return cleaned[:64]
    return s[:64]


def normalize_slot_key(raw_key: str | None) -> str | None:
    """Normalize a dot-separated slot key (up to 4 segments, e.g. ``'db.primary'``)."""
    if not raw_key:
        return None
    cleaned = re.sub(r"[^a-z0-9._-]+", ".", raw_key.lower().strip()).strip(".")
    cleaned = re.sub(r"\.{2,}", ".", cleaned)
    if not cleaned:
        return None
    parts = [p for p in cleaned.split(".") if p][:4]
    out = ".".join(parts)[:64]
    return out if SLOT_RE.match(out) else None


def normalize_category(raw_cat: str | None) -> str:
    """Map a raw category label to one of the 9 core classes or ``custom:<slug>``."""
    if not raw_cat:
        return "Preference"
    s = raw_cat.strip()
    for c in CORE_CATEGORIES:
        if s.lower() == c.lower():
            return c
    if s.lower().startswith("custom:"):
        slug = re.sub(r"[^a-z0-9_]+", "_", s[7:].lower()).strip("_")
        return f"custom:{slug[:32]}" if slug else "Preference"
    slug = re.sub(r"[^a-z0-9_]+", "_", s.lower()).strip("_")
    return f"custom:{slug[:32]}" if slug else "Preference"


def normalize_concept_hub(raw_hub: str | None, category: str) -> str:
    """Slugify a concept-hub label (falling back to ``<category>_general``)."""
    if not raw_hub:
        return category.lower().replace(":", "_") + "_general"
    slug = re.sub(r"[^a-z0-9_]+", "_", raw_hub.lower().strip()).strip("_")
    return slug[:48] or "general"


def make_memory_id(norm_pi: str, scope: str, tau_obs: float) -> str:
    """Generate deterministic ``mem_<sha256[:12]>`` ID from proposition, scope, and clock."""
    payload = f"{norm_pi.lower()}|{scope.lower()}|{tau_obs:.4f}".encode("utf-8")
    return "mem_" + hashlib.sha256(payload).hexdigest()[:12]


def make_hub_id(scope: str, concept_slug: str) -> str:
    """Generate deterministic ``hub_<sha256[:10]>`` ID for an L=1 concept hub."""
    raw = f"hub|{scope.lower()}|{concept_slug.lower()}".encode("utf-8")
    return "hub_" + hashlib.sha256(raw).hexdigest()[:10]


def make_category_id(category: str) -> str:
    """Generate deterministic ``cat_<slug>`` ID for an L=2 category root."""
    slug = re.sub(r"[^a-z0-9_]+", "_", category.lower()).strip("_")
    return f"cat_{slug}"


def l2_normalize(vec: list[float] | tuple[float, ...]) -> tuple[float, ...]:
    """Scale ``vec`` to unit L2 norm (returning all zeros if norm <= 1e-12)."""
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        return tuple(0.0 for _ in vec)
    inv = 1.0 / norm
    return tuple(x * inv for x in vec)


def pack_vector(vec: list[float] | tuple[float, ...], mode: str = "float32") -> bytes:
    """Pack unit-normalized vector into compact SQLite BLOB."""
    if mode == "int8":
        peak = max((abs(x) for x in vec), default=1.0) or 1.0
        scale = peak / 127.0
        q = [max(-127, min(127, round(x / scale))) for x in vec]
        return b"I8" + struct.pack("<f", scale) + struct.pack(f"{len(q)}b", *q)
    return b"F3" + struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> tuple[float, ...]:
    """Unpack BLOB written by pack_vector (also accepts legacy raw float32)."""
    if len(blob) >= 2 and blob[:2] == b"F3":
        raw = blob[2:]
        return struct.unpack(f"<{len(raw) // 4}f", raw)
    if len(blob) >= 6 and blob[:2] == b"I8":
        (scale,) = struct.unpack("<f", blob[2:6])
        raw = blob[6:]
        ints = struct.unpack(f"{len(raw)}b", raw)
        return tuple(i * scale for i in ints)
    return struct.unpack(f"<{len(blob) // 4}f", blob)


def cosine_unit(a: tuple[float, ...] | list[float], b: tuple[float, ...] | list[float]) -> float:
    """Dot product of pre-L2-normalized vectors clamped to [-1, 1]."""
    if len(a) != len(b) or not a:
        return 0.0
    if _SUMPROD is not None:
        val = float(_SUMPROD(a, b))
    else:
        val = sum(map(operator.mul, a, b))
    if val > 1.0:
        return 1.0
    if val < -1.0:
        return -1.0
    return val


_FROM_TO_SHIFT_RE = re.compile(
    r"(?i)\b(moved|relocated|move|switched|switch|changed|change|transitioned|migrated|migrate|upgraded|upgrade)\s+from\s+.+?\s+to\s+"
)
_REPLACED_WITH_RE = re.compile(r"(?i)\breplaced\s+.+?\s+with\s+")
_OFF_AND_NOW_RE = re.compile(
    r"(?i)\b(?:migrated|moved|switched|transitioned|shifted|dropped|retired|deprecated|stopped\s+using)\s+(?:off|away\s+from\s+)?(?:(?!\band\s+now\b).)+?\s+and\s+now\s+"
)
_NO_LONGER_NOW_RE = re.compile(
    r"(?i)\bno\s+longer\s+(?:use|using|live\s+in|run|running)\s+[^.;,]+[;,]\s*"
)


def canonicalize_active_transition(text: str) -> str:
    """Project a superseding transition sentence to its current-state clause for active context.

    Only strips explicit syntactic prior-value clauses (e.g. ``moved from X to Y``,
    ``replaced X with Y``, ``migrated off X and now ...``). Raw verbatim text
    remains preserved in storage for provenance, audits, and diffing.
    """
    raw = text.strip()
    if not raw:
        return raw
    out = _FROM_TO_SHIFT_RE.sub(r"\1 to ", raw)
    out = _REPLACED_WITH_RE.sub("switched to ", out)
    out = _OFF_AND_NOW_RE.sub("now ", out)
    out = _NO_LONGER_NOW_RE.sub("", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out if len(out) >= 3 else raw


def format_memory_line(category: str, confidence: float, scope: str, pi: str, replaced_note: str | None = None) -> str:
    """Format one compact Markdown bullet line for prompt context injection."""
    base = f"- [{category} | C={confidence:.2f} | {scope}] {pi}"
    if replaced_note:
        return f"{base} (replaces: {replaced_note})"
    return base
