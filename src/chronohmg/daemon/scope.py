"""Git-aware repository scope detection and namespace sanitization for ``chronohmgd``."""

from __future__ import annotations

import os
from pathlib import Path
import re
from urllib.parse import urlparse

from ..encoding import normalize_scope

_ORIGIN_SECTION_RE = re.compile(r'^\s*\[\s*remote\s+"origin"\s*\]\s*$', re.IGNORECASE)
_SECTION_HEADER_RE = re.compile(r"^\s*\[.+\]\s*$")
_URL_LINE_RE = re.compile(r"^\s*url\s*=\s*(.+?)\s*$", re.IGNORECASE)
_SCP_REMOTE_RE = re.compile(r"^(?:[^@\s/:]+@)?[^:\s/]+:(.+)$")
_SLUG_BAD_RE = re.compile(r"[^a-z0-9._-]+")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")

MAX_REPO_SLUG_LEN = 48


def _slugify_repo_name(raw_name: str) -> str:
    """Normalize a repository name into a safe lowercase slug (max 48 chars)."""
    s = _CTRL_RE.sub("", raw_name).strip().rstrip("/\\")
    if s.lower().endswith(".git"):
        s = s[:-4]
    s = s.lower().replace(" ", "-")
    s = _SLUG_BAD_RE.sub("-", s)
    s = s.strip("._-")
    if len(s) > MAX_REPO_SLUG_LEN:
        s = s[:MAX_REPO_SLUG_LEN].rstrip("._-")
    return s


def _repo_name_from_remote_url(url: str) -> str:
    """Extract the repository directory segment from HTTPS, SSH, SCP, or local git remote URLs."""
    cleaned = _CTRL_RE.sub("", url).strip()
    if not cleaned:
        return ""
    path_part = ""
    if "://" in cleaned:
        parsed = urlparse(cleaned)
        path_part = parsed.path or ""
    else:
        scp = _SCP_REMOTE_RE.match(cleaned)
        # Distinguish SCP git@host:org/repo.git from Windows drive paths like C:\repos\foo.
        if scp and not (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha()):
            path_part = scp.group(1)
        else:
            path_part = cleaned
    path_part = path_part.replace("\\", "/").rstrip("/")
    if not path_part:
        return ""
    leaf = path_part.rsplit("/", 1)[-1]
    return _slugify_repo_name(leaf)


def _read_origin_url(git_dir: Path) -> str | None:
    """Parse ``[remote "origin"] url = ...`` from ``.git/config`` using pure stdlib."""
    cfg_path = git_dir / "config"
    if not cfg_path.is_file():
        return None
    try:
        content = cfg_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    in_origin = False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if _SECTION_HEADER_RE.match(stripped):
            in_origin = bool(_ORIGIN_SECTION_RE.match(stripped))
            continue
        if in_origin:
            match = _URL_LINE_RE.match(line)
            if match:
                return match.group(1).strip()
    return None


def sanitize_scope(raw: str) -> str:
    """Strip dangerous characters cleanly while preserving ``repo:name``, ``work``, ``personal``, and ``global``."""
    if not isinstance(raw, str):
        return "global"
    cleaned = _CTRL_RE.sub("", raw).strip().lower()
    if not cleaned:
        return "global"
    if cleaned.startswith("repo:"):
        slug = _slugify_repo_name(cleaned[5:])
        return f"repo:{slug}" if slug else "global"
    if cleaned in ("global", "personal", "work", "college"):
        return cleaned
    # Remove path traversal and separator characters before delegating to core normalizer.
    cleaned = cleaned.replace("..", "-").replace("\\", "-").replace("/", "-")
    return normalize_scope(cleaned)


def detect_repo_root(cwd: str | Path | None = None) -> Path | None:
    """Walk up parent directories from ``cwd`` (or ``os.getcwd()``) to locate the nearest git root."""
    try:
        start = Path(cwd if cwd is not None else os.getcwd()).expanduser().resolve()
    except OSError:
        return None
    if start.is_file():
        start = start.parent
    for candidate in (start, *start.parents):
        try:
            if (candidate / ".git").exists():
                return candidate
        except OSError:
            continue
    return None


def detect_repo_scope(cwd: str | Path | None = None, *, default: str = "global") -> str:
    """Return ``repo:<slug>`` for the git repository containing ``cwd``, or ``default`` outside git."""
    root = detect_repo_root(cwd)
    if root is None:
        return sanitize_scope(default)
    dot_git = root / ".git"
    slug = ""
    try:
        if dot_git.is_dir():
            origin_url = _read_origin_url(dot_git)
            if origin_url:
                slug = _repo_name_from_remote_url(origin_url)
    except OSError:
        slug = ""
    if not slug:
        slug = _slugify_repo_name(root.name)
    if not slug:
        return sanitize_scope(default)
    return f"repo:{slug}"
