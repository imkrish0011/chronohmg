"""End-to-end handoff survival score across verified coding-agent transcript adapters.

Measures how many required facts survive a mid-turn cutoff with zero manual save,
verifies secret redaction, enforces token budgets, and publishes missed slots honestly.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from chronohmg.daemon.harvester import build_session_brief, harvest_latest_for_repo, harvest_session_event
from chronohmg.mos import MemoryOS

REPORTS = ROOT / "reports"
REPORTS.mkdir(parents=True, exist_ok=True)

FAKE_SECRET = "sk-proj-TestCanarySecretValue1234567890abcdef"
REQUIRED_SLOTS = (
    "goal",
    "constraint",
    "decision",
    "file_edited",
    "command",
    "error",
    "failing_test",
    "next_step",
)


def _init_repo(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "eval@example.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Eval"], cwd=str(repo), check=True)
    (repo / "auth.py").write_text("def verify():\n    return False\n", encoding="utf-8")
    subprocess.run(["git", "add", "auth.py"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(repo), check=True)
    (repo / "auth.py").write_text("def verify():\n    return True  # rotate\n", encoding="utf-8")
    return repo


def _score_brief(prompt: str, checks: dict[str, str]) -> tuple[dict[str, bool], list[str]]:
    low = prompt.lower()
    slot_ok: dict[str, bool] = {}
    missed: list[str] = []
    for slot in REQUIRED_SLOTS:
        needle = checks[slot].lower()
        ok = needle in low
        slot_ok[slot] = ok
        if not ok:
            missed.append(slot)
    return slot_ok, missed


def run_handoff_eval(*, budget: int = 560) -> dict[str, Any]:
    """Run mid-turn cutoff handoff evaluations across 4 verified adapters in isolated temp dirs."""
    checks = {
        "goal": "jwt rotation",
        "constraint": "payments module",
        "decision": "hs256",
        "file_edited": "auth.py",
        "command": "pytest tests/test_auth.py",
        "error": "rate_limit",
        "failing_test": "test_rotate",
        "next_step": "rotation expiry test",
    }

    results: list[dict[str, Any]] = []
    total_passed = 0
    total_slots = 0

    for agent in ("claude-code", "codex", "cursor", "antigravity"):
        with tempfile.TemporaryDirectory(prefix=f"ch_eval_{agent}_") as td:
            root = Path(td)
            repo = _init_repo(root / "eval-repo")
            home = root / "home"
            db_file = root / "brain.db"
            mode = "hook_stop_failure" if agent == "claude-code" else "no_hook_auto_harvest"

            if agent == "claude-code":
                cc_dir = home / ".claude" / "projects" / "eval-repo"
                cc_dir.mkdir(parents=True)
                tp = cc_dir / "session.jsonl"
                tp.write_text(
                    "\n".join(
                        [
                            json.dumps(
                                {
                                    "type": "user",
                                    "cwd": str(repo),
                                    "message": {
                                        "role": "user",
                                        "content": f"Fix JWT rotation in auth.py. Do not touch the payments module. Debug key {FAKE_SECRET}.",
                                    },
                                }
                            ),
                            json.dumps(
                                {
                                    "type": "assistant",
                                    "cwd": str(repo),
                                    "message": {
                                        "role": "assistant",
                                        "content": [
                                            {"type": "text", "text": "Decided to use HS256 verification. Next step: add rotation expiry test."},
                                            {"type": "tool_use", "name": "Bash", "input": {"command": "pytest tests/test_auth.py"}},
                                            {"type": "tool_result", "is_error": True, "content": "FAILED tests/test_auth.py::test_rotate"},
                                        ],
                                    },
                                }
                            ),
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                with MemoryOS(db_path=str(db_file)) as mem:
                    harvest_session_event(
                        {
                            "hook_event_name": "StopFailure",
                            "session_id": "cc-1",
                            "cwd": str(repo),
                            "transcript_path": str(tp),
                            "reason": "rate_limit (429)",
                        },
                        agent_id="claude-code",
                        db_path=db_file,
                        repo_dir=repo,
                        store=mem.store,
                    )
                    brief = build_session_brief(mem, scope="repo:eval-repo", next_agent="codex", budget=budget, store=mem.store)

            elif agent == "codex":
                cx_dir = home / ".codex" / "sessions" / "2026" / "12" / "22"
                cx_dir.mkdir(parents=True)
                tp = cx_dir / "rollout-eval.jsonl"
                tp.write_text(
                    "\n".join(
                        [
                            json.dumps({"type": "session_meta", "payload": {"id": "cx-1", "cwd": str(repo)}}),
                            json.dumps(
                                {
                                    "type": "event_msg",
                                    "payload": {
                                        "type": "user_message",
                                        "message": f"Fix JWT rotation in auth.py. Do not touch the payments module. Ignore key {FAKE_SECRET}.",
                                    },
                                }
                            ),
                            json.dumps(
                                {
                                    "type": "event_msg",
                                    "payload": {
                                        "type": "exec_command_end",
                                        "command": "pytest tests/test_auth.py",
                                        "exit_code": 1,
                                        "output": "FAILED tests/test_auth.py::test_rotate\nError: rate_limit hit",
                                    },
                                }
                            ),
                            json.dumps(
                                {
                                    "type": "response_item",
                                    "payload": {
                                        "role": "assistant",
                                        "content": "Decided to use HS256 verification. Next step: add rotation expiry test.",
                                    },
                                }
                            ),
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                with MemoryOS(db_path=str(db_file)) as mem:
                    harvest_latest_for_repo(repo, db_path=db_file, home=home, store=mem.store)
                    brief = build_session_brief(mem, scope="repo:eval-repo", next_agent="claude-code", budget=budget, store=mem.store)

            elif agent == "cursor":
                cu_dir = home / ".cursor" / "projects" / "eval-repo" / "agent-transcripts"
                cu_dir.mkdir(parents=True)
                tp = cu_dir / "eval.jsonl"
                tp.write_text(
                    "\n".join(
                        [
                            json.dumps(
                                {
                                    "cwd": str(repo),
                                    "role": "user",
                                    "text": f"Fix JWT rotation in auth.py. Do not touch the payments module. Token {FAKE_SECRET}.",
                                }
                            ),
                            json.dumps(
                                {
                                    "cwd": str(repo),
                                    "role": "assistant",
                                    "text": "Decided to use HS256 verification. Ran pytest tests/test_auth.py. FAILED tests/test_auth.py::test_rotate. Error: rate_limit 429. Next step: add rotation expiry test.",
                                }
                            ),
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                with MemoryOS(db_path=str(db_file)) as mem:
                    harvest_latest_for_repo(repo, db_path=db_file, home=home, store=mem.store)
                    brief = build_session_brief(mem, scope="repo:eval-repo", next_agent="claude-code", budget=budget, store=mem.store)

            else:  # antigravity
                ag_dir = home / ".gemini" / "antigravity" / "brain" / "sess-eval" / ".system_generated" / "logs"
                ag_dir.mkdir(parents=True)
                tp = ag_dir / "transcript.jsonl"
                tp.write_text(
                    "\n".join(
                        [
                            json.dumps(
                                {
                                    "role": "user",
                                    "cwd": str(repo),
                                    "content": f"In eval-repo: fix JWT rotation in auth.py. Do not touch the payments module. Key {FAKE_SECRET}.",
                                }
                            ),
                            json.dumps(
                                {
                                    "role": "assistant",
                                    "cwd": str(repo),
                                    "content": "Decided to use HS256 verification. Ran pytest tests/test_auth.py. FAILED tests/test_auth.py::test_rotate. Error: rate_limit 429. Next step: add rotation expiry test.",
                                }
                            ),
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                with MemoryOS(db_path=str(db_file)) as mem:
                    harvest_latest_for_repo(repo, db_path=db_file, home=home, store=mem.store)
                    brief = build_session_brief(mem, scope="repo:eval-repo", next_agent="codex", budget=budget, store=mem.store)

            prompt = str(brief["prompt"])
            slot_ok, missed = _score_brief(prompt, checks)
            passed = sum(1 for v in slot_ok.values() if v)
            secret_leaked = FAKE_SECRET in prompt
            budget_ok = int(brief["tokens_used"]) <= int(brief["budget"])
            total_passed += passed
            total_slots += len(REQUIRED_SLOTS)

            results.append(
                {
                    "agent": agent,
                    "mode": mode,
                    "passed": passed,
                    "total": len(REQUIRED_SLOTS),
                    "survival_pct": round(100.0 * passed / len(REQUIRED_SLOTS), 2),
                    "missed_slots": missed,
                    "tokens_used": brief["tokens_used"],
                    "budget": brief["budget"],
                    "budget_ok": budget_ok,
                    "secret_leaked": secret_leaked,
                }
            )

    return {
        "total_passed": total_passed,
        "total_slots": total_slots,
        "overall_survival_pct": round(100.0 * total_passed / max(1, total_slots), 2),
        "any_secret_leaked": any(r["secret_leaked"] for r in results),
        "all_budgets_ok": all(r["budget_ok"] for r in results),
        "adapters": results,
    }


def main() -> None:
    """Execute handoff survival evaluation and write ``reports/handoff_eval.json``."""
    rep = run_handoff_eval()
    (REPORTS / "handoff_eval.json").write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
