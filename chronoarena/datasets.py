"""Builtin synthetic benchmark slices and real LoCoMo/LongMemEval JSON loaders.

The builtin scenarios returned by :func:`load_builtin_scenarios` are synthetic,
hand-authored slices modeled after multi-session LoCoMo and LongMemEval task
shapes. They are explicitly tagged ``builtin-locomo-style`` and
``builtin-longmemeval-style`` and must not be confused with the official
externally published LoCoMo or LongMemEval corpora.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .interfaces import Query, Scenario, Turn

_LOCOMO_CATEGORY_MAP: dict[int | str, str] = {
    1: "locomo_single_hop",
    2: "locomo_temporal",
    3: "locomo_open_domain",
    4: "locomo_multi_hop",
    5: "locomo_adversarial",
    "1": "locomo_single_hop",
    "2": "locomo_temporal",
    "3": "locomo_open_domain",
    "4": "locomo_multi_hop",
    "5": "locomo_adversarial",
}


def load_builtin_scenarios() -> list[Scenario]:
    """Return synthetic builtin multi-session personal and coding-agent scenarios.

    Each scenario is tagged ``builtin-locomo-style`` or
    ``builtin-longmemeval-style`` to distinguish it transparently from official
    downloaded benchmark datasets.
    """
    personal_evolution = Scenario(
        scenario_id="builtin_locomo_personal_evolution",
        title="Personal Preference Evolution (Builtin LoCoMo-Style)",
        source="builtin-locomo-style",
        description=(
            "Synthetic multi-session slice modeled after LoCoMo preference updates, "
            "long-horizon recall, and a general-knowledge CNE bypass check. "
            "Not the official downloaded LoCoMo corpus."
        ),
        turns=[
            Turn(
                turn_id="pe_s1_t1",
                text="I live in Austin and commute by bicycle to the downtown studio.",
                scope="personal",
                source_tier="explicit",
                slot_key="home.city",
                category="Personal",
                concept_hub="living_situation",
                salience=0.88,
                tau_override=1.0,
            ),
            Turn(
                turn_id="pe_s1_t2",
                text="My morning coffee order is always oat milk cortado from Houndstooth.",
                scope="personal",
                source_tier="explicit",
                slot_key="food.coffee",
                category="Preference",
                concept_hub="daily_habits",
                salience=0.82,
                tau_override=1.5,
            ),
            Turn(
                turn_id="pe_s1_t3",
                text="My sister Maya is training for the Chicago Marathon in October.",
                scope="personal",
                source_tier="explicit",
                category="Personal",
                concept_hub="family_events",
                salience=0.86,
                tau_override=2.0,
            ),
            Turn(
                turn_id="pe_s1_t4",
                text="We adopted a rescue terrier named Pippin who loves squeaky carrots.",
                scope="personal",
                source_tier="explicit",
                category="Personal",
                concept_hub="pets",
                salience=0.84,
                tau_override=2.5,
            ),
            Turn(
                turn_id="pe_s2_t1",
                text="I picked up a mechanical split keyboard for ergonomic wrist posture.",
                scope="personal",
                source_tier="explicit",
                category="Environment",
                concept_hub="desk_setup",
                salience=0.72,
                tau_override=4.0,
            ),
            Turn(
                turn_id="pe_s2_t2",
                text="Update: I switched from oat milk cortado to black pour-over coffee.",
                scope="personal",
                source_tier="explicit",
                slot_key="food.coffee",
                is_shift=True,
                category="Preference",
                concept_hub="daily_habits",
                salience=0.90,
                tau_override=5.0,
            ),
            Turn(
                turn_id="pe_s3_t1",
                text="We just finalized our move from Austin to Seattle for the new role.",
                scope="personal",
                source_tier="explicit",
                slot_key="home.city",
                is_shift=True,
                category="Personal",
                concept_hub="living_situation",
                salience=0.94,
                tau_override=8.0,
            ),
            Turn(
                turn_id="pe_s3_t2",
                text="On weekends I now enjoy bouldering at the Ballard gym with coworkers.",
                scope="personal",
                source_tier="explicit",
                category="Preference",
                concept_hub="weekend_hobbies",
                salience=0.78,
                tau_override=8.5,
            ),
        ],
        queries=[
            Query(
                query_id="pe_q1_current_city",
                question="Where do I currently live?",
                expected_substrings=["Seattle"],
                forbidden_substrings=["Austin"],
                scope="personal",
                budget=512,
                category="temporal_shift",
            ),
            Query(
                query_id="pe_q2_current_coffee",
                question="What is my current morning coffee order?",
                expected_substrings=["black pour-over"],
                forbidden_substrings=["oat milk cortado"],
                scope="personal",
                budget=512,
                category="preference_evolution",
            ),
            Query(
                query_id="pe_q3_sister_marathon",
                question="Which marathon is my sister Maya training for?",
                expected_substrings=["Chicago Marathon"],
                scope="personal",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="pe_q4_bypass_algo",
                question="What is the time complexity of binary search on a sorted array?",
                expected_substrings=[],
                scope="personal",
                budget=512,
                category="cne_bypass",
                expect_bypass=True,
            ),
        ],
    )

    coding_sessions = Scenario(
        scenario_id="builtin_longmemeval_coding_sessions",
        title="Multi-Session Coding Agent Memory (Builtin LongMemEval-Style)",
        source="builtin-longmemeval-style",
        description=(
            "Synthetic multi-session coding-agent slice modeled after LongMemEval "
            "knowledge updates, cross-session technical recall, and CNE bypass. "
            "Not the official downloaded LongMemEval corpus."
        ),
        turns=[
            Turn(
                turn_id="cs_s1_t1",
                text="The billing service uses PostgreSQL 16 with Alembic migrations.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="db.engine",
                category="Environment",
                concept_hub="billing_infra",
                salience=0.90,
                tau_override=1.0,
            ),
            Turn(
                turn_id="cs_s1_t2",
                text="For Python linting we initially configured flake8 with max-line-length 100.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="lint.tool",
                category="Constraint",
                concept_hub="code_style",
                salience=0.82,
                tau_override=1.5,
            ),
            Turn(
                turn_id="cs_s1_t3",
                text="All public API handlers must emit structured JSON logs with request_id.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="obs.log_format",
                category="Constraint",
                concept_hub="observability",
                salience=0.88,
                tau_override=2.0,
            ),
            Turn(
                turn_id="cs_s2_t1",
                text="Reviewed yesterday's sprint velocity chart during standup meeting.",
                scope="repo:billing",
                source_tier="inferred",
                category="Project",
                concept_hub="sprint_notes",
                salience=0.45,
                tau_override=3.0,
            ),
            Turn(
                turn_id="cs_s2_t2",
                text="Team lunch was rescheduled to Thursday afternoon at noon.",
                scope="repo:billing",
                source_tier="inferred",
                category="Personal",
                concept_hub="team_social",
                salience=0.40,
                tau_override=3.5,
            ),
            Turn(
                turn_id="cs_s3_t1",
                text="Decision update: we replaced flake8 with ruff check and ruff format across CI.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="lint.tool",
                is_shift=True,
                category="Decision",
                concept_hub="code_style",
                salience=0.92,
                tau_override=5.0,
            ),
            Turn(
                turn_id="cs_s3_t2",
                text="We standardized API pagination on opaque cursor tokens instead of page offsets.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="api.pagination",
                category="Decision",
                concept_hub="api_contract",
                salience=0.89,
                tau_override=5.5,
            ),
            Turn(
                turn_id="cs_s4_t1",
                text="Test suite runs under pytest with asyncio_mode set to auto in pyproject.toml.",
                scope="repo:billing",
                source_tier="explicit",
                slot_key="test.runner",
                category="Environment",
                concept_hub="testing_setup",
                salience=0.85,
                tau_override=7.0,
            ),
        ],
        queries=[
            Query(
                query_id="cs_q1_linter_update",
                question="Which Python linter and formatter do we currently run in CI?",
                expected_substrings=["ruff"],
                forbidden_substrings=["flake8"],
                scope="repo:billing",
                budget=512,
                category="knowledge_update",
            ),
            Query(
                query_id="cs_q2_log_format",
                question="What logging format must public API handlers emit?",
                expected_substrings=["structured JSON", "request_id"],
                scope="repo:billing",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="cs_q3_pagination",
                question="How should API pagination be implemented in the billing service?",
                expected_substrings=["opaque cursor"],
                scope="repo:billing",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="cs_q4_bypass_net",
                question="Explain the difference between a TCP connection and a UDP datagram.",
                expected_substrings=[],
                scope="repo:billing",
                budget=512,
                category="cne_bypass",
                expect_bypass=True,
            ),
        ],
    )

    trip_planning = Scenario(
        scenario_id="builtin_locomo_trip_planning",
        title="Conference & Trip Planning (Builtin LoCoMo-Style)",
        source="builtin-locomo-style",
        description=(
            "Synthetic multi-session planning slice verifying temporal destination "
            "replacement, enduring dietary constraint recall, and CNE bypass. "
            "Not the official downloaded LoCoMo corpus."
        ),
        turns=[
            Turn(
                turn_id="tp_s1_t1",
                text="I am planning to attend the autumn systems summit in Madrid.",
                scope="personal",
                source_tier="explicit",
                slot_key="travel.destination",
                category="Goal",
                concept_hub="autumn_trip",
                salience=0.87,
                tau_override=1.0,
            ),
            Turn(
                turn_id="tp_s1_t2",
                text="Please always avoid restaurant suggestions containing peanuts due to my allergy.",
                scope="personal",
                source_tier="explicit",
                slot_key="health.allergy",
                category="Constraint",
                concept_hub="dietary_safety",
                salience=0.95,
                tau_override=1.5,
            ),
            Turn(
                turn_id="tp_s1_t3",
                text="My lightning talk abstract covers Raft leader leases and clock drift bounds.",
                scope="personal",
                source_tier="explicit",
                category="Project",
                concept_hub="conference_talk",
                salience=0.83,
                tau_override=2.0,
            ),
            Turn(
                turn_id="tp_s2_t1",
                text="Travel update: the autumn systems summit moved from Madrid to Lisbon.",
                scope="personal",
                source_tier="explicit",
                slot_key="travel.destination",
                is_shift=True,
                category="Goal",
                concept_hub="autumn_trip",
                salience=0.93,
                tau_override=5.0,
            ),
            Turn(
                turn_id="tp_s2_t2",
                text="I booked a refundable room near the Chiado neighborhood for three nights.",
                scope="personal",
                source_tier="explicit",
                category="Decision",
                concept_hub="autumn_trip",
                salience=0.81,
                tau_override=5.5,
            ),
        ],
        queries=[
            Query(
                query_id="tp_q1_destination",
                question="Which city is the autumn systems summit taking place in?",
                expected_substrings=["Lisbon"],
                forbidden_substrings=["Madrid"],
                scope="personal",
                budget=512,
                category="temporal_shift",
            ),
            Query(
                query_id="tp_q2_allergy",
                question="What dietary allergy constraint must be respected when recommending food?",
                expected_substrings=["peanuts"],
                scope="personal",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="tp_q3_talk",
                question="What topic is my lightning talk abstract covering?",
                expected_substrings=["Raft leader leases"],
                scope="personal",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="tp_q4_bypass_bio",
                question="How does photosynthesis convert sunlight into chemical energy?",
                expected_substrings=[],
                scope="personal",
                budget=512,
                category="cne_bypass",
                expect_bypass=True,
            ),
        ],
    )

    workspace_rules = Scenario(
        scenario_id="builtin_longmemeval_workspace_rules",
        title="Developer Workspace Standards (Builtin LongMemEval-Style)",
        source="builtin-longmemeval-style",
        description=(
            "Synthetic LongMemEval-style coding-workspace scenario covering package "
            "manager migration, security standing constraints, and CNE bypass. "
            "Not the official downloaded LongMemEval corpus."
        ),
        turns=[
            Turn(
                turn_id="wr_s1_t1",
                text="For dependency management we originally installed packages with poetry.",
                scope="work",
                source_tier="explicit",
                slot_key="python.pkg_manager",
                category="Environment",
                concept_hub="python_tooling",
                salience=0.82,
                tau_override=1.0,
            ),
            Turn(
                turn_id="wr_s1_t2",
                text="Never commit local .env files or raw credentials into git repositories.",
                scope="work",
                source_tier="explicit",
                slot_key="security.env_commit",
                category="Security",
                concept_hub="git_hygiene",
                salience=0.96,
                tau_override=1.5,
            ),
            Turn(
                turn_id="wr_s2_t1",
                text="Our release checklist requires semantic versioning tags matching vMAJOR.MINOR.PATCH.",
                scope="work",
                source_tier="explicit",
                slot_key="release.tagging",
                category="Constraint",
                concept_hub="release_process",
                salience=0.86,
                tau_override=3.0,
            ),
            Turn(
                turn_id="wr_s3_t1",
                text="Tooling shift: we migrated off poetry and now manage dependencies with uv lock.",
                scope="work",
                source_tier="explicit",
                slot_key="python.pkg_manager",
                is_shift=True,
                category="Decision",
                concept_hub="python_tooling",
                salience=0.93,
                tau_override=6.0,
            ),
        ],
        queries=[
            Query(
                query_id="wr_q1_pkg_manager",
                question="Which tool do we currently use for Python dependency management?",
                expected_substrings=["uv lock"],
                forbidden_substrings=["poetry"],
                scope="work",
                budget=512,
                category="knowledge_update",
            ),
            Query(
                query_id="wr_q2_git_rule",
                question="What git hygiene security rule applies to local environment files?",
                expected_substrings=[".env"],
                scope="work",
                budget=512,
                category="multi_session_recall",
            ),
            Query(
                query_id="wr_q3_bypass_math",
                question="What is the Pythagorean theorem formula for a right triangle?",
                expected_substrings=[],
                scope="work",
                budget=512,
                category="cne_bypass",
                expect_bypass=True,
            ),
        ],
    )

    return [personal_evolution, coding_sessions, trip_planning, workspace_rules]


def _extract_locomo_sessions(conversation: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Collect ordered ``(session_key, utterances)`` pairs from a LoCoMo conversation."""
    indexed: list[tuple[int, str, list[dict[str, Any]]]] = []
    for key, val in conversation.items():
        if key.startswith("session_") and not key.endswith("_date_time") and isinstance(val, list):
            suffix = key.split("_", 1)[1]
            try:
                order = int(suffix)
            except ValueError:
                order = 10_000
            indexed.append((order, key, val))
    indexed.sort(key=lambda item: (item[0], item[1]))
    return [(key, items) for _, key, items in indexed]


def load_locomo_json(path: str | Path) -> list[Scenario]:
    """Load official LoCoMo JSON format (``conversation`` sessions + ``qa`` pairs).

    Args:
        path: Path to a LoCoMo JSON file (e.g., ``locomo10.json``).

    Returns:
        List of :class:`Scenario` objects tagged ``source="locomo-json"``.
    """
    file_path = Path(path)
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        records = [raw]
    elif isinstance(raw, list):
        records = raw
    else:
        raise ValueError(f"Unsupported LoCoMo JSON root type: {type(raw).__name__}")

    scenarios: list[Scenario] = []
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            continue
        sample_id = str(rec.get("sample_id") or f"sample_{idx}")
        conv = rec.get("conversation") or {}
        if not isinstance(conv, dict):
            raise ValueError(f"LoCoMo record '{sample_id}' missing dict 'conversation'")

        turns: list[Turn] = []
        tau = 1.0
        for session_key, utterances in _extract_locomo_sessions(conv):
            session_date = conv.get(f"{session_key}_date_time")
            for u_idx, utt in enumerate(utterances):
                if not isinstance(utt, dict):
                    continue
                speaker = str(utt.get("speaker") or "Speaker").strip()
                text = str(utt.get("text") or "").strip()
                if not text:
                    continue
                dia_id = str(utt.get("dia_id") or f"{session_key}_{u_idx}")
                prefix = f"[{session_date}] " if session_date else ""
                turns.append(
                    Turn(
                        turn_id=f"{sample_id}_{dia_id}",
                        text=f"{prefix}{speaker}: {text}",
                        scope="personal",
                        source_tier="explicit",
                        category="Personal",
                        concept_hub=session_key,
                        salience=0.82,
                        tau_override=tau,
                    )
                )
                tau += 0.25

        queries: list[Query] = []
        for q_idx, qa in enumerate(rec.get("qa") or []):
            if not isinstance(qa, dict):
                continue
            question = str(qa.get("question") or "").strip()
            answer = qa.get("answer")
            if not question:
                continue
            raw_cat = qa.get("category")
            cat_label = _LOCOMO_CATEGORY_MAP.get(raw_cat, f"locomo_cat_{raw_cat}" if raw_cat is not None else "locomo_qa")
            expected: list[str] = []
            forbidden: list[str] = []
            if answer is not None and str(answer).strip():
                expected.append(str(answer).strip())
            elif qa.get("adversarial_answer"):
                forbidden.append(str(qa["adversarial_answer"]).strip())
            else:
                continue
            queries.append(
                Query(
                    query_id=f"{sample_id}_q{q_idx}",
                    question=question,
                    expected_substrings=expected,
                    forbidden_substrings=forbidden,
                    scope="personal",
                    budget=640,
                    category=cat_label,
                )
            )

        scenarios.append(
            Scenario(
                scenario_id=f"locomo_{sample_id}",
                title=f"LoCoMo Conversation {sample_id}",
                source="locomo-json",
                description=f"Loaded from LoCoMo JSON file {file_path.name}.",
                turns=turns,
                queries=queries,
            )
        )
    return scenarios


def _read_json_or_jsonl(file_path: Path) -> list[dict[str, Any]]:
    """Parse either a standard JSON document or newline-delimited JSONL records."""
    text = file_path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if file_path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    raise ValueError(f"Unsupported LongMemEval JSON root type: {type(parsed).__name__}")


def load_longmemeval_json(path: str | Path) -> list[Scenario]:
    """Load official LongMemEval JSON or JSONL (``haystack_sessions`` + QA fields).

    Args:
        path: Path to a LongMemEval ``.json`` or ``.jsonl`` file.

    Returns:
        List of :class:`Scenario` objects tagged ``source="longmemeval-json"``.
    """
    file_path = Path(path)
    records = _read_json_or_jsonl(file_path)
    scenarios: list[Scenario] = []

    for idx, rec in enumerate(records):
        qid = str(rec.get("question_id") or f"lme_{idx}")
        q_type = str(rec.get("question_type") or "longmemeval_qa")
        question = str(rec.get("question") or "").strip()
        answer = rec.get("answer")
        if not question:
            continue

        haystack = rec.get("haystack_sessions") or []
        session_ids = rec.get("haystack_session_ids") or []
        session_dates = rec.get("haystack_dates") or []

        turns: list[Turn] = []
        tau = 1.0
        for s_idx, session in enumerate(haystack):
            if not isinstance(session, list):
                continue
            sid = str(session_ids[s_idx]) if s_idx < len(session_ids) else f"s{s_idx}"
            sdate = str(session_dates[s_idx]) if s_idx < len(session_dates) else ""
            for m_idx, msg in enumerate(session):
                if not isinstance(msg, dict):
                    continue
                role = str(msg.get("role") or "user").strip().lower()
                content = str(msg.get("content") or "").strip()
                if not content:
                    continue
                prefix = f"[{sdate}] " if sdate else ""
                tier = "explicit" if role == "user" else "confirmed"
                turns.append(
                    Turn(
                        turn_id=f"{qid}_{sid}_m{m_idx}",
                        text=f"{prefix}{role}: {content}",
                        scope="personal",
                        source_tier=tier,
                        category="Personal",
                        concept_hub=f"session_{sid}",
                        salience=0.84 if role == "user" else 0.72,
                        tau_override=tau,
                    )
                )
                tau += 0.25

        expected: list[str] = []
        if answer is not None and str(answer).strip():
            expected.append(str(answer).strip())

        scenarios.append(
            Scenario(
                scenario_id=f"longmemeval_{qid}",
                title=f"LongMemEval {qid} ({q_type})",
                source="longmemeval-json",
                description=f"Loaded from LongMemEval file {file_path.name}.",
                turns=turns,
                queries=[
                    Query(
                        query_id=f"{qid}_q0",
                        question=question,
                        expected_substrings=expected,
                        scope="personal",
                        budget=640,
                        category=q_type,
                    )
                ],
            )
        )
    return scenarios
