"""Pre-ingest secret & PII redaction scanner (logs rule names only, never matched secrets)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

_SECRET_BLOCK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_key", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("stripe_live_key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
]

_MASK_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED_JWT]",
    ),
    (
        "url_credentials",
        re.compile(r"(://)([^:\s/@]+):([^@\s/]+)(@)"),
        r"\1\2:[REDACTED]\4",
    ),
    (
        "auth_header",
        re.compile(r"(?i)\b(authorization\s*:\s*(?:bearer|basic|token)\s+)([^\s\"',;]+)"),
        r"\1[REDACTED]",
    ),
    (
        "cli_secret_flag",
        re.compile(
            r"(?i)(--(?:password|passwd|pwd|passphrase|passcode|secret|api[-_]?key|"
            r"access[-_]?token|auth[-_]?token|token))"
            r"(\s+)(?!-)([\"'][^\"']+[\"']|[^\s,;]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    (
        "env_secret_assign",
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:password|passwd|pwd|passphrase|passcode|secret|"
            r"api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)|[A-Z0-9]+_pass|pass)"
            r"(\s*[:=]\s*)(?:\"[^\"]+\"|'[^']+'|[^\s\"',;]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    (
        "prose_password",
        re.compile(
            r"(?i)\b("
            r"(?:password|passwd|pwd|passphrase|passcode|secret|api[\s_-]?key|"
            r"access[\s_-]?token|auth[\s_-]?token|token)"
            r"(?:\s+(?:for|of)(?:\s+[A-Za-z0-9_.-]+){1,3})?"
            r")(\s+(?:is|was)\s+)"
            r"(?!(?:required|missing|empty|invalid|incorrect|wrong|set|unset|stored|hashed|"
            r"encrypted|expired|reset|changed|too|not|valid|ok|optional|configured|provided|"
            r"checked|verified|used|passed|masked|redacted|a|an|the|in|on|from|for|to|at)\b)"
            r"(\"[^\"]+\"|'[^']+'|[^\s,;]+)"
        ),
        r"\1\2[REDACTED]",
    ),
]

_CANDIDATE_BLOB_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{28,}\b")
_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{32,64}$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def shannon_entropy(s: str) -> float:
    """Compute character-level Shannon entropy of ``s`` in bits per character."""
    if not s:
        return 0.0
    freq: dict[str, int] = {}
    for ch in s:
        freq[ch] = freq.get(ch, 0) + 1
    n = float(len(s))
    return -sum((c / n) * math.log2(c / n) for c in freq.values())


@dataclass
class ScanResult:
    """Output of :func:`scan_and_redact` with sanitized text and matched rule names only."""

    sanitized: str
    blocked_rules: list[str]
    masked_rules: list[str]

    @property
    def has_blocked(self) -> bool:
        """Return ``True`` if any high-confidence secret block rule matched."""
        return bool(self.blocked_rules)

    @property
    def all_rules(self) -> list[str]:
        """Return deduplicated list of all matched block and mask rule names."""
        return list(dict.fromkeys(self.blocked_rules + self.masked_rules))


def scan_and_redact(text: str) -> ScanResult:
    """Detect high-confidence secrets (blocked) and mask tokens/assignments/entropy blobs."""
    blocked: list[str] = []
    masked: list[str] = []
    out = text

    for rule, pat in _SECRET_BLOCK_PATTERNS:
        if pat.search(out):
            blocked.append(rule)
            out = pat.sub(f"[REDACTED_{rule.upper()}]", out)

    for rule, pat, repl in _MASK_PATTERNS:
        if pat.search(out):
            masked.append(rule)
            out = pat.sub(repl, out)

    def _check_blob(m: re.Match[str]) -> str:
        tok = m.group(0)
        # Allowlist git SHAs, UUIDs, pure snake/kebab identifiers without mixed case+digits
        if _HEX_SHA_RE.match(tok) or _UUID_RE.match(tok):
            return tok
        if "REDACTED" in tok:
            return tok
        has_upper = any(c.isupper() for c in tok)
        has_lower = any(c.islower() for c in tok)
        has_digit = any(c.isdigit() for c in tok)
        if (has_upper and has_lower and has_digit) and shannon_entropy(tok) > 4.5:
            if "high_entropy_blob" not in masked:
                masked.append("high_entropy_blob")
            return "[REDACTED_SECRET]"
        return tok

    out = _CANDIDATE_BLOB_RE.sub(_check_blob, out)
    return ScanResult(sanitized=out, blocked_rules=blocked, masked_rules=masked)
