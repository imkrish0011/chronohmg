"""Configuration loader and security validator for the ``chronohmgd`` daemon."""

from __future__ import annotations

from dataclasses import dataclass, fields
import json
import os
from pathlib import Path
from typing import Any

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def default_home_dir() -> Path:
    """Return the default per-user ChronoHMG state directory (``~/.chronohmg``)."""
    return Path.home() / ".chronohmg"


@dataclass
class DaemonConfig:
    """Runtime settings for ``chronohmgd`` HTTP server, MCP bridge, and live dashboard."""

    host: str = "127.0.0.1"
    port: int = 7437
    db_path: str = str(default_home_dir() / "brain.db")
    cold_log: str = str(default_home_dir() / "archive.jsonl")
    budget: int = 640
    default_scope: str = "global"
    strict_scope: bool = False
    rate_limit_writes_per_min: int = 60
    auth_token: str | None = None
    max_request_bytes: int = 1_048_576  # 1 MiB safety cap
    compact_interval_sec: float = 0.0  # 0 = manual/API only; >0 runs background compaction sweep

    def validate(self) -> None:
        """Validate network binding, port bounds, and safety invariants."""
        if not (0 <= self.port <= 65535):
            raise ValueError(f"port must be in [0, 65535], got {self.port}")
        if self.budget < 0:
            raise ValueError(f"budget must be >= 0, got {self.budget}")
        if self.max_request_bytes < 1024:
            raise ValueError("max_request_bytes must be >= 1024")
        if self.rate_limit_writes_per_min < 0:
            raise ValueError("rate_limit_writes_per_min must be >= 0")
        if self.compact_interval_sec < 0.0:
            raise ValueError("compact_interval_sec must be >= 0")
        if self.host.strip().lower() not in _LOOPBACK_HOSTS and not self.auth_token:
            raise ValueError(
                f"Refusing to bind non-loopback host {self.host!r} without auth_token. "
                "Use 127.0.0.1 or set CHRONOHMGD_AUTH_TOKEN."
            )

    @property
    def base_url(self) -> str:
        """Return the canonical localhost HTTP base URL for clients and dashboard."""
        host = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"http://{host}:{self.port}"

    @classmethod
    def from_file(cls, path: str | Path) -> "DaemonConfig":
        """Load and validate daemon settings from a JSON file (defaults if missing)."""
        p = Path(path).expanduser()
        if not p.exists():
            cfg = cls()
            cfg.validate()
            return cfg
        raw: dict[str, Any] = json.loads(p.read_text(encoding="utf-8"))
        valid = {f.name for f in fields(cls)}
        cfg = cls(**{k: v for k, v in raw.items() if k in valid})
        cfg.validate()
        return cfg

    def with_env_overrides(self, prefix: str = "CHRONOHMGD_") -> "DaemonConfig":
        """Return a validated copy with ``{prefix}{FIELD}`` environment overrides applied."""
        data: dict[str, Any] = {f.name: getattr(self, f.name) for f in fields(self)}
        for f in fields(self):
            key = prefix + f.name.upper()
            if key not in os.environ:
                continue
            val = os.environ[key]
            cur = data[f.name]
            if isinstance(cur, bool):
                data[f.name] = val.lower() in ("1", "true", "yes", "on")
            elif isinstance(cur, int):
                data[f.name] = int(val)
            elif isinstance(cur, float):
                data[f.name] = float(val)
            elif f.name == "auth_token":
                data[f.name] = val or None
            else:
                data[f.name] = val
        cfg = DaemonConfig(**data)
        cfg.validate()
        return cfg
