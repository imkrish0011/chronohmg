"""Owner-only local bearer token management for ``chronohmgd`` and its clients."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import subprocess
import sys
from pathlib import Path

from .config import default_home_dir

TOKEN_FILENAME = "daemon.token"


def resolve_token_path(db_path: str | Path | None = None, *, token_path: str | Path | None = None) -> Path:
    """Resolve the owner-only token file path colocated with ``db_path`` (or ``~/.chronohmg``)."""
    if token_path is not None:
        return Path(token_path).expanduser()
    if db_path is not None and str(db_path) != ":memory:":
        p = Path(db_path).expanduser()
        return p.parent / TOKEN_FILENAME
    return default_home_dir() / TOKEN_FILENAME


def _apply_owner_only_permissions(path: Path) -> None:
    """Best-effort restriction of ``path`` to the current OS user only."""
    if os.name == "nt":
        username = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        if not username:
            return
        try:
            subprocess.run(
                [
                    "icacls",
                    str(path),
                    "/inheritance:r",
                    "/grant:r",
                    f"{username}:(R,W)",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_or_create_token(
    db_path: str | Path | None = None,
    *,
    token_path: str | Path | None = None,
    explicit_token: str | None = None,
) -> tuple[str, Path | None]:
    """Return ``(token, path)``, generating and persisting a 256-bit token if missing.

    If ``explicit_token`` is non-empty, returns it directly without touching disk.
    For ``:memory:`` databases with no explicit token file, generates an ephemeral
    in-memory token so tests remain isolated from the user's real home directory.
    """
    if explicit_token and explicit_token.strip():
        return explicit_token.strip(), None
    if db_path is not None and str(db_path) == ":memory:" and token_path is None:
        return secrets.token_urlsafe(32), None

    path = resolve_token_path(db_path, token_path=token_path)
    if path.is_file():
        try:
            existing = path.read_text(encoding="utf-8").strip()
            if len(existing) >= 16:
                return existing, path
        except OSError:
            pass

    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    try:
        fd = os.open(str(tmp), flags, 0o600)
        try:
            os.write(fd, (token + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        _apply_owner_only_permissions(tmp)
        os.replace(tmp, path)
        _apply_owner_only_permissions(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return token, path


def read_local_token(
    db_path: str | Path | None = None,
    *,
    token_path: str | Path | None = None,
) -> str | None:
    """Read an existing local daemon token from env or disk without creating one."""
    env_tok = os.environ.get("CHRONOHMGD_AUTH_TOKEN", "").strip()
    if env_tok:
        return env_tok
    candidates: list[Path] = []
    if token_path is not None:
        candidates.append(Path(token_path).expanduser())
    if db_path is not None and str(db_path) != ":memory:":
        candidates.append(resolve_token_path(db_path))
    candidates.append(default_home_dir() / TOKEN_FILENAME)
    for cand in candidates:
        if cand.is_file():
            try:
                tok = cand.read_text(encoding="utf-8").strip()
                if tok:
                    return tok
            except OSError:
                continue
    return None


def derive_ui_cookie_value(token: str) -> str:
    """Derive a domain-separated HMAC session value so raw bearer token is never put in cookies."""
    digest = hmac.new(token.encode("utf-8"), b"chronohmg-ui-session-v1", hashlib.sha256).hexdigest()
    return digest


def verify_secret(supplied: str, expected: str) -> bool:
    """Constant-time UTF-8 comparison for bearer tokens and session cookie values."""
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def is_loopback_hostname(host_header: str | None) -> bool:
    """Return ``True`` only when ``Host`` names loopback (``127.0.0.1``, ``localhost``, ``[::1]``)."""
    if not host_header:
        return False
    raw = host_header.strip().lower()
    if not raw or any(ch in raw for ch in (" ", "\t", "/", "\\", "@")):
        return False
    if raw.startswith("["):
        end = raw.find("]")
        if end == -1:
            return False
        hostname = raw[1:end]
        rest = raw[end + 1 :]
        if rest and (not rest.startswith(":") or not rest[1:].isdigit()):
            return False
        return hostname == "::1"
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) != 2 or not parts[1].isdigit():
            return False
        hostname = parts[0]
    else:
        hostname = raw
    return hostname in ("127.0.0.1", "localhost")


def is_allowed_origin(origin_header: str | None, *, allowed_port: int | None = None) -> bool:
    """Allow absent ``Origin`` (non-browser clients) or strictly matching loopback origins."""
    if not origin_header:
        return True
    raw = origin_header.strip().lower()
    if raw == "null":
        return False
    if not (raw.startswith("http://") or raw.startswith("https://")):
        return False
    without_scheme = raw.split("://", 1)[1]
    if "/" in without_scheme or "?" in without_scheme or "#" in without_scheme:
        return False
    if not is_loopback_hostname(without_scheme):
        return False
    if allowed_port is not None:
        if without_scheme.startswith("["):
            rest = without_scheme[without_scheme.find("]") + 1 :]
            if rest.startswith(":") and int(rest[1:]) != allowed_port:
                return False
        elif ":" in without_scheme:
            if int(without_scheme.split(":", 1)[1]) != allowed_port:
                return False
        elif allowed_port not in (80, 443):
            return False
    return True


def is_json_content_type(content_type: str | None) -> bool:
    """Return ``True`` only when ``Content-Type`` media type is ``application/json``."""
    if not content_type:
        return False
    media = content_type.split(";", 1)[0].strip().lower()
    return media == "application/json"


def mask_platform_note() -> str:
    """Describe token file permission enforcement for the active OS."""
    if sys.platform.startswith("win"):
        return "owner-only NTFS ACL (icacls)"
    return "POSIX mode 0600"
