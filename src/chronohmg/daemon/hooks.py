"""Ultra-fast, never-hanging deterministic IDE and git hook handlers for ``chronohmgd``.

Every handler enforces a short HTTP timeout (``<= 1.5s``), falls back cleanly
to embedded SQLite WAL when the daemon is offline, scrubs/blocks secrets prior
to ingestion or disk writes, and degrades safely instead of blocking coding tools.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from ..config import ChronoConfig
from ..models import SecretDetectedError
from ..mos import MemoryOS
from ..redact import scan_and_redact
from .auth import read_local_token
from .scope import detect_repo_root, detect_repo_scope, sanitize_scope
from .sync import MANAGED_START, sync_repo_files
from .tracker import AgentActivityTracker, derive_checkpoint_path

DEFAULT_HOOK_TIMEOUT = 1.5
_MAX_STOP_LINES = 5

_DECISION_PATTERN = re.compile(
    r"(?i)\b("
    r"decided|decision:|rule:|constraint:|architecture:|convention:|"
    r"always\s+|never\s+|must\s+|we\s+use\s+|use\s+\w+\s+instead\s+of|"
    r"switch(?:ed|ing)?\s+to|migrat(?:ed|e|ing)\s+to|replac(?:ed|e|ing)\s+|"
    r"deprecated|removed\s+|next\s*step:|todo:"
    r")"
)
_NOISE_LINE_PATTERN = re.compile(
    r"^(?:\s*```|\s*\{|\s*\}|\s*\[|\s*\]|traceback\b|file \"|at\s+\w+|\s*\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}|debug:|info:|warning:|error:)",
    re.IGNORECASE,
)


def _clamp_timeout(timeout: float) -> float:
    return max(0.1, min(1.5, float(timeout)))


def _http_get_json(url: str, *, token: str | None, agent_id: str, timeout: float) -> dict[str, Any]:
    headers = {"X-ChronoHMG-Agent": agent_id}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=_clamp_timeout(timeout)) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("daemon returned non-object JSON")
        return data


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    *,
    token: str | None,
    agent_id: str,
    timeout: float,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json", "X-ChronoHMG-Agent": agent_id}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=_clamp_timeout(timeout)) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("daemon returned non-object JSON")
        return data


def _can_open_embedded_db(db_path: str) -> bool:
    if db_path == ":memory:":
        return True
    p = Path(db_path).expanduser()
    return p.exists() and p.is_file()


def _refresh_agents_md_if_managed(
    repo_root: Path | None,
    *,
    daemon_url: str,
    db_path: str,
    scope: str,
    agent_id: str,
    token: str | None,
    timeout: float,
) -> bool:
    if repo_root is None:
        return False
    agents_file = repo_root / "AGENTS.md"
    if not agents_file.is_file():
        return False
    try:
        content = agents_file.read_text(encoding="utf-8")
    except OSError:
        return False
    if MANAGED_START not in content:
        return False
    try:
        _http_post_json(
            f"{daemon_url.rstrip('/')}/v1/sync",
            {"repo_dir": str(repo_root), "scope": scope, "targets": ["AGENTS.md"]},
            token=token,
            agent_id=agent_id,
            timeout=timeout,
        )
        return True
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        pass
    if db_path == ":memory:" or not _can_open_embedded_db(db_path):
        return False
    try:
        cp_path = derive_checkpoint_path(db_path)
        tracker = AgentActivityTracker(checkpoint_path=cp_path)
        with MemoryOS(db_path=db_path, config=ChronoConfig()) as mem:
            sync_repo_files(mem, tracker=tracker, repo_dir=repo_root, scope=scope, targets=("AGENTS.md",))
        return True
    except Exception:
        return False


def _extract_candidate_text(payload_text: str | None) -> str:
    if not payload_text:
        return ""
    stripped = payload_text.strip()
    if not stripped:
        return ""
    if stripped[0] in "{[":
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            # Never ingest raw broken JSON blobs as memory.
            return ""
        if not isinstance(parsed, dict):
            return ""
        parts: list[str] = []
        for key in ("last_assistant_message", "summary", "message", "transcript_summary", "text", "reason"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
        return "\n".join(parts)
    return stripped


def _select_durable_decision_lines(text: str) -> list[str]:
    if not text:
        return []
    out: list[str] = []
    seen: set[str] = set()
    in_fence = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line:
            continue
        if line.startswith(("-", "*", "•")):
            line = line.lstrip("-*•").strip()
        if len(line) < 12 or len(line) > 300:
            continue
        if _NOISE_LINE_PATTERN.search(line):
            continue
        if not _DECISION_PATTERN.search(line):
            continue
        norm = line.lower()
        if norm in seen:
            continue
        seen.add(norm)
        out.append(line)
        if len(out) >= _MAX_STOP_LINES:
            break
    return out


def handle_session_start(
    *,
    daemon_url: str,
    db_path: str,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
    budget: int = 420,
    token: str | None = None,
    timeout: float = DEFAULT_HOOK_TIMEOUT,
) -> str:
    """Fetch or build the compact ChronoHMG handoff brief for ``SessionStart`` IDE hooks."""
    resolved_scope = sanitize_scope(scope) if scope else detect_repo_scope(cwd)
    eff_token = token if token is not None else read_local_token(db_path)
    budget_cap = max(32, int(budget))
    params: dict[str, str | int] = {"scope": resolved_scope, "budget": budget_cap, "next_agent": agent_id}
    if cwd and str(cwd).strip():
        params["cwd"] = str(cwd).strip()
    qs = urllib.parse.urlencode(params)
    try:
        data = _http_get_json(
            f"{daemon_url.rstrip('/')}/v1/handoff?{qs}",
            token=eff_token,
            agent_id=agent_id,
            timeout=timeout,
        )
        prompt = str(data.get("prompt", "")).strip()
        if prompt:
            return scan_and_redact(prompt).sanitized
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        pass

    if _can_open_embedded_db(db_path):
        try:
            from .harvester import build_session_brief, harvest_latest_for_repo

            cp_path = derive_checkpoint_path(db_path)
            tracker = AgentActivityTracker(checkpoint_path=cp_path)
            with MemoryOS(db_path=db_path, config=ChronoConfig()) as mem:
                if cwd and str(cwd).strip():
                    harvest_latest_for_repo(cwd, db_path=db_path, store=mem.store, scope=resolved_scope)
                if mem.store.get_session_checkpoint(resolved_scope) is not None:
                    brief = build_session_brief(mem, scope=resolved_scope, next_agent=agent_id, budget=budget_cap)
                    prompt = str(brief.get("prompt", "")).strip()
                    return scan_and_redact(prompt).sanitized if prompt else ""
                packet = tracker.build_handoff_packet(mem, resolved_scope, budget=budget_cap, next_agent=agent_id)
            prompt = str(packet.get("prompt", "")).strip()
            return scan_and_redact(prompt).sanitized if prompt else ""
        except Exception:
            return ""
    return ""


def _ingest_line(
    text: str,
    *,
    daemon_url: str,
    db_path: str,
    scope: str,
    agent_id: str,
    source_tier: str,
    token: str | None,
    timeout: float,
) -> tuple[str, int, int]:
    """Ingest one line via daemon HTTP or embedded WAL; returns ``(mode, stored_count, dropped_count)``."""
    stored_statuses = {"activated", "staged", "replaced", "corroborated", "forked"}
    try:
        resp = _http_post_json(
            f"{daemon_url.rstrip('/')}/v1/ingest",
            {
                "text": text,
                "scope": scope,
                "agent_id": agent_id,
                "source_tier": source_tier,
            },
            token=token,
            agent_id=agent_id,
            timeout=timeout,
        )
        acts = resp.get("actions") or []
        stored = sum(1 for a in acts if isinstance(a, dict) and a.get("status") in stored_statuses)
        dropped = sum(1 for a in acts if isinstance(a, dict) and a.get("status") == "dropped")
        return "daemon", stored, dropped
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            return "rejected", 0, 0
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        pass

    if not _can_open_embedded_db(db_path):
        return "offline", 0, 0
    eff_tier = "explicit" if source_tier == "confirmed" else source_tier
    if eff_tier not in ("explicit", "inferred", "untrusted"):
        eff_tier = "inferred"
    try:
        with MemoryOS(db_path=db_path, config=ChronoConfig()) as mem:
            res = mem.ingest(text, scope=scope, agent_id=agent_id, source_tier=eff_tier)
        stored = sum(1 for a in res.actions if a.status in stored_statuses)
        dropped = sum(1 for a in res.actions if a.status == "dropped")
        return "embedded", stored, dropped
    except SecretDetectedError:
        return "rejected", 0, 0
    except Exception:
        return "error", 0, 0


def handle_stop(
    *,
    daemon_url: str,
    db_path: str,
    payload_text: str | None = None,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
    token: str | None = None,
    timeout: float = DEFAULT_HOOK_TIMEOUT,
) -> dict[str, Any]:
    """Extract durable decisions from a ``Stop`` hook payload, harvest session state, and refresh ``AGENTS.md``."""
    repo_root = detect_repo_root(cwd)
    resolved_scope = sanitize_scope(scope) if scope else detect_repo_scope(cwd)
    eff_token = token if token is not None else read_local_token(db_path)

    # Always attempt zero-token transcript + git session harvesting first (even if offline or mid-turn).
    harvested = False
    if payload_text and payload_text.strip().startswith("{"):
        try:
            parsed_payload = json.loads(payload_text)
            if isinstance(parsed_payload, dict) and db_path != ":memory:":
                from .harvester import harvest_session_event

                h_res = harvest_session_event(
                    parsed_payload,
                    agent_id=agent_id,
                    db_path=db_path,
                    repo_dir=repo_root or cwd,
                    scope=resolved_scope,
                )
                harvested = bool(h_res.get("saved") or h_res.get("ok"))
        except (json.JSONDecodeError, OSError, ValueError):
            pass

    raw_text = _extract_candidate_text(payload_text)
    candidates = _select_durable_decision_lines(raw_text)

    ingested = 0
    dropped = 0
    skipped_secrets = 0
    blocked_rules: list[str] = []
    mode = "skipped"

    for line in candidates:
        scan = scan_and_redact(line)
        if scan.has_blocked:
            skipped_secrets += 1
            for rule in scan.blocked_rules:
                if rule not in blocked_rules:
                    blocked_rules.append(rule)
            continue
        clean_line = scan.sanitized.strip()
        if not clean_line:
            continue
        outcome, stored_n, dropped_n = _ingest_line(
            clean_line,
            daemon_url=daemon_url,
            db_path=db_path,
            scope=resolved_scope,
            agent_id=agent_id,
            source_tier="inferred",
            token=eff_token,
            timeout=timeout,
        )
        if outcome in ("daemon", "embedded"):
            ingested += stored_n
            dropped += dropped_n
            mode = outcome
        elif mode == "skipped":
            mode = outcome

    synced = _refresh_agents_md_if_managed(
        repo_root,
        daemon_url=daemon_url,
        db_path=db_path,
        scope=resolved_scope,
        agent_id=agent_id,
        token=eff_token,
        timeout=timeout,
    )
    return {
        "ok": True,
        "scope": resolved_scope,
        "ingested": ingested,
        "dropped": dropped,
        "candidates": len(candidates),
        "skipped_secrets": skipped_secrets,
        "blocked_rules": blocked_rules,
        "mode": mode,
        "synced": synced,
        "harvested": harvested,
    }


def _handle_harvest_only_event(
    event_name: str,
    *,
    db_path: str,
    payload_text: str | None = None,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
) -> dict[str, Any]:
    """Handle ``UserPromptSubmit``, ``PreCompact``, and ``StopFailure`` deterministically with zero LLM tokens."""
    if not payload_text or not payload_text.strip().startswith("{"):
        return {"ok": True, "event": event_name, "saved": False}
    try:
        parsed = json.loads(payload_text)
    except json.JSONDecodeError:
        return {"ok": True, "event": event_name, "saved": False}
    if not isinstance(parsed, dict):
        return {"ok": True, "event": event_name, "saved": False}
    parsed.setdefault("hook_event_name", event_name)
    if db_path == ":memory:":
        return {"ok": True, "event": event_name, "saved": False}
    try:
        from .harvester import harvest_session_event

        return harvest_session_event(parsed, agent_id=agent_id, db_path=db_path, repo_dir=cwd, scope=scope)
    except Exception:
        return {"ok": True, "event": event_name, "saved": False}


def handle_user_prompt_submit(
    *,
    db_path: str,
    payload_text: str | None = None,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
) -> dict[str, Any]:
    """Save the user's latest prompt/constraints incrementally when ``UserPromptSubmit`` fires."""
    return _handle_harvest_only_event(
        "UserPromptSubmit", db_path=db_path, payload_text=payload_text, cwd=cwd, scope=scope, agent_id=agent_id
    )


def handle_pre_compact(
    *,
    db_path: str,
    payload_text: str | None = None,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
) -> dict[str, Any]:
    """Snapshot transcript and git state right before context compaction (``PreCompact``)."""
    return _handle_harvest_only_event(
        "PreCompact", db_path=db_path, payload_text=payload_text, cwd=cwd, scope=scope, agent_id=agent_id
    )


def handle_stop_failure(
    *,
    db_path: str,
    payload_text: str | None = None,
    cwd: str | None = None,
    scope: str | None = None,
    agent_id: str = "claude-code",
) -> dict[str, Any]:
    """Snapshot transcript, git diff, and failure reason immediately on ``StopFailure`` (e.g. rate limit)."""
    return _handle_harvest_only_event(
        "StopFailure", db_path=db_path, payload_text=payload_text, cwd=cwd, scope=scope, agent_id=agent_id
    )


def handle_post_commit(
    *,
    daemon_url: str,
    db_path: str,
    repo_dir: str | None = None,
    token: str | None = None,
    timeout: float = DEFAULT_HOOK_TIMEOUT,
) -> dict[str, Any]:
    """Read the latest git commit subject, secret-scan it, ingest as ``confirmed``, and refresh ``AGENTS.md``."""
    repo_root = detect_repo_root(repo_dir)
    if repo_root is None:
        return {"ok": True, "status": "not_a_git_repo", "ingested": 0, "synced": False}
    resolved_scope = detect_repo_scope(repo_root)

    try:
        proc = subprocess.run(
            ["git", "log", "-1", "--pretty=%s"],
            cwd=str(repo_root),
            capture_output=True,
            timeout=_clamp_timeout(timeout),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": True, "status": "git_unavailable", "ingested": 0, "synced": False}

    if proc.returncode != 0:
        return {"ok": True, "status": "git_error", "ingested": 0, "synced": False}

    subject = proc.stdout.decode("utf-8", errors="replace").strip()
    if not subject:
        return {"ok": True, "status": "empty_subject", "ingested": 0, "synced": False}

    scan = scan_and_redact(subject)
    if scan.has_blocked:
        return {
            "ok": True,
            "status": "secret_blocked",
            "ingested": 0,
            "blocked_rules": scan.blocked_rules,
            "synced": False,
        }

    clean_subject = f"Commit: {scan.sanitized}"
    eff_token = token if token is not None else read_local_token(db_path)
    outcome, stored_n, _dropped_n = _ingest_line(
        clean_subject,
        daemon_url=daemon_url,
        db_path=db_path,
        scope=resolved_scope,
        agent_id="git-hook",
        source_tier="explicit",
        token=eff_token,
        timeout=timeout,
    )
    synced = _refresh_agents_md_if_managed(
        repo_root,
        daemon_url=daemon_url,
        db_path=db_path,
        scope=resolved_scope,
        agent_id="git-hook",
        token=eff_token,
        timeout=timeout,
    )
    return {
        "ok": True,
        "status": "ingested" if stored_n > 0 else outcome,
        "scope": resolved_scope,
        "ingested": stored_n,
        "mode": outcome,
        "synced": synced,
    }
