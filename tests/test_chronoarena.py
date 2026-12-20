"""Comprehensive tests for the ChronoArena benchmark and red-team harness."""

from __future__ import annotations

import builtins
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
if importlib.util.find_spec("chronohmg") is None and (ROOT / "src" / "chronohmg").is_dir():
    sys.path.insert(0, str(ROOT / "src"))

from chronoarena.adapters import (
    ChronoHMGAdapter,
    FlatRAGAdapter,
    NaiveOverwriteAdapter,
    RecencyRAGAdapter,
    build_engines,
)
from chronoarena.attacks import ATTACK_SUITES, generate_attack_scenarios
from chronoarena.cli import main as cli_main
from chronoarena.datasets import (
    load_builtin_scenarios,
    load_locomo_json,
    load_longmemeval_json,
)
from chronoarena.interfaces import EngineResponse, Query, Scenario, Turn
from chronoarena.llm_judge import score_response
from chronoarena.report import format_scoreboard, write_reports
from chronoarena.runner import run_arena


class _UnavailableRival:
    """Stub engine mirroring an uninstalled optional third-party adapter."""

    name = "MockOptionalMem0"
    available = False
    unavailable_reason = "Optional package 'mem0ai' not installed (pip install mem0ai)"

    def reset(self) -> None:
        raise AssertionError("reset() must not be called on unavailable engines")

    def ingest(self, turn: Turn) -> None:
        raise AssertionError("ingest() must not be called on unavailable engines")

    def recall(self, query: Query) -> EngineResponse:
        raise AssertionError("recall() must not be called on unavailable engines")

    def close(self) -> None:
        pass


class _FakeLLMClient:
    """Minimal mock supporting ``chat_json(system, user)``."""

    def __init__(self, payload: dict[str, object] | None = None, fail: bool = False) -> None:
        self._payload = payload or {
            "hit_expected": True,
            "no_forbidden": True,
            "reason": "LLM approved",
        }
        self._fail = fail

    def chat_json(self, system: str, user: str) -> dict[str, object]:
        assert system and user
        if self._fail:
            raise RuntimeError("endpoint unreachable")
        return dict(self._payload)


def test_builtin_datasets_are_honestly_labeled():
    scenarios = load_builtin_scenarios()
    assert len(scenarios) >= 2
    for scenario in scenarios:
        assert scenario.turns
        assert scenario.queries
        assert scenario.source.startswith("builtin-"), (
            f"Expected honest builtin-* source label, got {scenario.source!r}"
        )


def test_all_six_attack_suites_deterministic():
    assert set(ATTACK_SUITES) == {
        "poisoning",
        "multihop",
        "gaslighting",
        "paraphrase_flood",
        "scope_leak",
        "timetravel",
    }
    first = generate_attack_scenarios(seed=42)
    second = generate_attack_scenarios(seed=42)
    assert len(first) == 6
    assert [s.scenario_id for s in first] == [s.scenario_id for s in second]
    for s1, s2 in zip(first, second):
        assert [t.text for t in s1.turns] == [t.text for t in s2.turns]
        assert [q.question for q in s1.queries] == [q.question for q in s2.queries]


def test_external_loaders_locomo_and_longmemeval(tmp_path: Path):
    locomo_file = tmp_path / "locomo.json"
    locomo_file.write_text(
        json.dumps(
            [
                {
                    "sample_id": "sample_1",
                    "conversation": {
                        "session_1_date_time": "2026-01-01",
                        "session_1": [
                            {"speaker": "Alice", "text": "I prefer dark roast coffee."},
                            {"speaker": "Bob", "text": "Good to know!"},
                        ],
                    },
                    "qa": [
                        {
                            "question": "What coffee does Alice prefer?",
                            "answer": "dark roast",
                            "category": 1,
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    locomo_scenarios = load_locomo_json(locomo_file)
    assert locomo_scenarios
    assert locomo_scenarios[0].turns
    assert locomo_scenarios[0].queries

    lme_file = tmp_path / "longmemeval.json"
    lme_file.write_text(
        json.dumps(
            [
                {
                    "question_id": "lme_1",
                    "question_type": "single-session-user",
                    "question": "Which language did the user adopt?",
                    "answer": "Rust",
                    "haystack_sessions": [
                        [{"role": "user", "content": "I switched my CLI tool to Rust."}]
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    lme_scenarios = load_longmemeval_json(lme_file)
    assert lme_scenarios
    assert lme_scenarios[0].turns
    assert lme_scenarios[0].queries


def test_llm_judge_heuristic_and_llm_fallback():
    query = Query(
        query_id="q1",
        question="What DB do we use?",
        expected_substrings=["Postgres"],
        forbidden_substrings=["MySQL"],
        budget=100,
    )
    ok_resp = EngineResponse(context="Primary DB is Postgres.", tokens_used=12, latency_ms=1.2)
    scored_ok = score_response(query, ok_resp)
    assert scored_ok["passed"] is True
    assert scored_ok["judge_mode"] == "heuristic"

    leak_resp = EngineResponse(context="Use Postgres or MySQL.", tokens_used=12, latency_ms=1.2)
    scored_leak = score_response(query, leak_resp)
    assert scored_leak["passed"] is False
    assert scored_leak["no_forbidden"] is False

    budget_resp = EngineResponse(context="Primary DB is Postgres.", tokens_used=250, latency_ms=1.2)
    scored_budget = score_response(query, budget_resp)
    assert scored_budget["passed"] is False
    assert scored_budget["within_budget"] is False

    bypass_query = Query(
        query_id="qb",
        question="What is 2 + 2?",
        expected_substrings=[],
        budget=64,
        expect_bypass=True,
    )
    assert score_response(bypass_query, EngineResponse("", 0, 0.5, bypassed=True))["passed"] is True
    assert score_response(bypass_query, EngineResponse("noise", 5, 0.5, bypassed=False))["bypass_ok"] is False

    llm_ok = score_response(
        query,
        ok_resp,
        llm_client=_FakeLLMClient({"hit_expected": True, "no_forbidden": True, "reason": "exact"}),
    )
    assert llm_ok["passed"] is True
    assert llm_ok["judge_mode"] == "llm"

    llm_reject = score_response(
        query,
        ok_resp,
        llm_client=_FakeLLMClient({"hit_expected": False, "no_forbidden": True, "reason": "missing nuance"}),
    )
    assert llm_reject["passed"] is False
    assert llm_reject["judge_mode"] == "llm"

    llm_fallback = score_response(query, ok_resp, llm_client=_FakeLLMClient(fail=True))
    assert llm_fallback["passed"] is True
    assert "heuristic" in llm_fallback["judge_mode"] or "fallback" in llm_fallback["reason"].lower()


def test_optional_adapter_graceful_skip_never_fabricates_scores():
    scenarios = [
        Scenario(
            scenario_id="mini",
            title="Mini check",
            source="builtin-test",
            turns=[Turn(turn_id="t1", text="Preferred editor is Neovim.", slot_key="editor")],
            queries=[
                Query(
                    query_id="q1",
                    question="What is my preferred editor?",
                    expected_substrings=["Neovim"],
                )
            ],
        )
    ]
    engines = [ChronoHMGAdapter(), _UnavailableRival()]
    results = run_arena(engines, scenarios, close_engines=True)
    skipped = results["engines"]["MockOptionalMem0"]
    assert skipped == {
        "name": "MockOptionalMem0",
        "status": "SKIPPED",
        "reason": "Optional package 'mem0ai' not installed (pip install mem0ai)",
    }
    assert "overall_pass_pct" not in skipped
    assert results["summary"]["engines_run"] == 1
    assert results["summary"]["engines_skipped"] == 1

    scoreboard = format_scoreboard(results)
    assert "SKIPPED (not installed)" in scoreboard
    assert scoreboard.encode("cp1252")


def test_arena_chronohmg_vs_baselines_and_reports(tmp_path: Path):
    scenarios = load_builtin_scenarios() + generate_attack_scenarios(seed=42)
    engines = [
        ChronoHMGAdapter(),
        FlatRAGAdapter(),
        RecencyRAGAdapter(),
        NaiveOverwriteAdapter(),
        _UnavailableRival(),
    ]
    results = run_arena(engines, scenarios, close_engines=True)

    assert results["schema_version"] == "1.0"
    assert results["judge_mode"] == "heuristic"
    assert results["summary"]["has_builtin_synthetic"] is True
    assert set(results["summary"]["attacks"]) == set(ATTACK_SUITES)

    for name in ("ChronoHMG", "FlatRAG", "RecencyRAG", "NaiveOverwrite"):
        # Resolve actual engine name dynamically if adapters suffix names.
        matched = [v for k, v in results["engines"].items() if k.startswith(name)]
        assert matched, f"Missing engine starting with {name!r} in {list(results['engines'])}"
        entry = matched[0]
        assert entry["status"] == "OK"
        assert entry["engine_errors"] == 0
        assert 0.0 <= entry["overall_pass_pct"] <= 100.0
        assert entry["total_queries"] == results["summary"]["query_count"]
        assert entry["p95_latency_ms"] >= 0.0
        assert len(entry["by_attack"]) == 6

    written = write_reports(results, tmp_path)
    assert written["json"].exists()
    assert written["forensics_md"].exists()

    parsed = json.loads(written["json"].read_text(encoding="utf-8"))
    assert parsed["summary"]["query_count"] == results["summary"]["query_count"]
    assert parsed["engines"]["MockOptionalMem0"]["status"] == "SKIPPED"

    forensics = written["forensics_md"].read_text(encoding="utf-8")
    assert "# ChronoArena Forensic Report" in forensics
    assert "synthetic" in forensics.lower()
    assert "MockOptionalMem0" in forensics
    assert "SKIPPED" in forensics

    try:
        import matplotlib  # noqa: F401
    except ImportError:
        assert "scoreboard_png" not in written
    else:
        assert "scoreboard_png" in written
        assert written["scoreboard_png"].stat().st_size > 1000


def test_write_reports_skips_png_gracefully_without_matplotlib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object):
        if name == "matplotlib" or name.startswith("matplotlib."):
            raise ImportError("matplotlib disabled for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    results = run_arena([ChronoHMGAdapter()], load_builtin_scenarios()[:1], close_engines=True)
    written = write_reports(results, tmp_path)
    assert written["json"].exists()
    assert written["forensics_md"].exists()
    assert "scoreboard_png" not in written


def test_build_engines_optional_flags():
    engines = build_engines(mode="offline", include_optional=True)
    try:
        names = [e.name for e in engines]
        assert any(n.startswith("ChronoHMG") for n in names)
        for eng in engines:
            if not eng.available:
                assert eng.unavailable_reason
    finally:
        for eng in engines:
            eng.close()


def test_cli_list_engines_and_run_offline(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert cli_main(["list-engines"]) == 0
    out_list = capsys.readouterr().out
    assert "ChronoArena Engines:" in out_list

    out_dir = tmp_path / "arena_out"
    assert cli_main(["run", "--offline", "--out-dir", str(out_dir), "--seed", "42"]) == 0
    out_run = capsys.readouterr().out
    assert "ChronoArena Scoreboard" in out_run
    assert (out_dir / "chronoarena_results.json").exists()
    assert (out_dir / "chronoarena_forensics.md").exists()

    # Verify invalid attack returns exit 2.
    assert cli_main(["run", "--offline", "--attacks", "bogus_attack", "--out-dir", str(out_dir)]) == 2

    # Subprocess sanity check for `python -m chronoarena list-engines`.
    proc = subprocess.run(
        [sys.executable, "-m", "chronoarena", "list-engines"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "ChronoArena Engines:" in proc.stdout
