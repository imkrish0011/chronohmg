"""Typed configuration dataclass for ChronoHMG (aligned with paper Chapters 8–12 & App. A)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any


@dataclass
class ChronoConfig:
    """All hyperparameters in one validated place."""

    # Importance function (Eq. 21)
    w_f: float = 1.0
    w_x: float = 0.8
    w_z: float = 0.7
    w_a: float = 0.6
    mu_age: float = 0.20
    theta_importance: float = 0.75
    logit_bias: float = 0.0
    use_local_centrality: bool = True
    centrality_c: float = 1.0

    # Beta confidence (Eq. 24–26)
    alpha_0: float = 2.0
    beta_0: float = 1.0
    theta_confidence: float = 0.70
    recency_discount_gamma: float = 1.0  # 1.0 = pure monotonic cumulative Beta

    # Graph evolution & similarity links (Eq. 30, Axiom 5.3)
    theta_link: float = 0.55
    lambda_graph: float = 0.20
    dedup_sim_threshold: float = 0.88
    replace_eps: float = 1e-4

    # Retrieval & packing (Eq. 31–34, 41)
    lambda_fresh: float = 0.012
    gamma_hop: float = 0.85
    seed_k: int = 10
    seed_phi: float = 0.5
    min_seed_sim: float = 0.08
    branch_rho: float = 0.5
    max_hops: int = 2
    token_budget: int = 640
    header_reserve_tokens: int = 16
    dup_theta: float = 0.85
    red_eta: float = 0.65

    # Tiered Cold-Archive Compaction (Thm. 10.10)
    delta_compact: float = 450.0
    cold_refuted_threshold: float = 0.45
    warm_stale_ttl: float | None = None  # optional fix for §13.3 warm-stale drift

    # v2 feature flags
    enable_scoped_forks: bool = True
    strict_scope: bool = False  # if True, disable global fallback for non-global queries
    enable_submodular: bool = True
    enable_prefetch: bool = True
    canonicalize_active_transitions: bool = True
    pref_alpha: float = 0.30
    pref_k_hub: int = 2
    pref_m_spec: int = 4

    # Encoding & safety
    embed_dim: int = 256
    vector_pack: str = "float32"  # "float32" | "int8"
    max_proposition_chars: int = 512
    strict_secret_redact: bool = True
    block_on_secret: bool = True  # True raises SecretDetectedError / records REDACT; False masks inline
    max_events_retained: int = 10_000
    rate_limit_writes_per_min: int = 0  # 0 = disabled (library default); daemon sets e.g. 60

    def validate(self) -> None:
        """Validate all hyperparameter ranges and raise ``ValueError`` on invalid settings."""
        if not (0.0 < self.theta_importance < 1.0):
            raise ValueError("theta_importance must be in (0, 1)")
        if not (0.0 < self.theta_confidence < 1.0):
            raise ValueError("theta_confidence must be in (0, 1)")
        if not (0.0 < self.theta_link <= 1.0):
            raise ValueError("theta_link must be in (0, 1]")
        if self.alpha_0 <= 0.0 or self.beta_0 <= 0.0:
            raise ValueError("alpha_0 and beta_0 must be strictly positive")
        if not (0.0 < self.recency_discount_gamma <= 1.0):
            raise ValueError("recency_discount_gamma must be in (0, 1]")
        if not (0.0 < self.lambda_graph < 1.0):
            raise ValueError("lambda_graph must be in (0, 1)")
        if self.lambda_fresh <= 0.0:
            raise ValueError("lambda_fresh must be > 0")
        if not (0.0 < self.gamma_hop <= 1.0):
            raise ValueError("gamma_hop must be in (0, 1]")
        if self.seed_k < 1 or not (0.0 < self.seed_phi <= 1.0):
            raise ValueError("seed_k >= 1 and seed_phi in (0, 1] required")
        if not (0.0 <= self.min_seed_sim < 1.0):
            raise ValueError("min_seed_sim must be in [0, 1)")
        if not (0.0 < self.branch_rho <= 1.0) or self.max_hops < 0:
            raise ValueError("branch_rho in (0, 1] and max_hops >= 0 required")
        if self.token_budget < 0 or self.header_reserve_tokens < 0:
            raise ValueError("token budgets must be >= 0")
        if not (0.0 < self.dup_theta <= 1.0) or not (0.0 <= self.red_eta <= 1.0):
            raise ValueError("dup_theta in (0, 1] and red_eta in [0, 1] required")
        if not (0.0 < self.pref_alpha < 1.0) or self.pref_k_hub < 1 or self.pref_m_spec < 0:
            raise ValueError("invalid prefetch parameters")
        if self.vector_pack not in ("float32", "int8"):
            raise ValueError("vector_pack must be 'float32' or 'int8'")
        if self.replace_eps <= 0.0 or self.replace_eps >= 0.1:
            raise ValueError("replace_eps must be in (0, 0.1)")

    @classmethod
    def from_file(cls, path: str | Path) -> "ChronoConfig":
        """Load and validate configuration from a JSON or TOML file (defaults if missing)."""
        p = Path(path)
        if not p.exists():
            return cls()
        raw: dict[str, Any]
        if p.suffix.lower() == ".json":
            raw = json.loads(p.read_text(encoding="utf-8"))
        elif p.suffix.lower() == ".toml":
            try:
                import tomllib  # Python 3.11+
            except ImportError as exc:
                raise RuntimeError("TOML configs require Python 3.11+; use JSON on 3.10.") from exc
            data = tomllib.loads(p.read_text(encoding="utf-8"))
            raw = {}
            for v in data.values():
                if isinstance(v, dict):
                    raw.update(v)
            for k, v in data.items():
                if not isinstance(v, dict):
                    raw[k] = v
        else:
            raise ValueError(f"Unsupported config format: {p.suffix}")
        valid_keys = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in raw.items() if k in valid_keys}
        cfg = cls(**filtered)
        cfg.validate()
        return cfg

    def with_env_overrides(self, prefix: str = "CHRONOHMG_") -> "ChronoConfig":
        """Return a validated copy with matching ``{prefix}{FIELD}`` environment overrides applied."""
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        for f in fields(self):
            env_key = prefix + f.name.upper()
            if env_key in os.environ:
                val = os.environ[env_key]
                cur = data[f.name]
                if isinstance(cur, bool):
                    data[f.name] = val.lower() in ("1", "true", "yes", "on")
                elif isinstance(cur, int):
                    data[f.name] = int(val)
                elif isinstance(cur, float):
                    data[f.name] = float(val)
                elif cur is None and f.name == "warm_stale_ttl":
                    data[f.name] = None if val.lower() in ("none", "null", "") else float(val)
                else:
                    data[f.name] = val
        cfg = ChronoConfig(**data)
        cfg.validate()
        return cfg
