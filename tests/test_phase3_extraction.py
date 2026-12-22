"""Phase 3 tests: extraction bugs, FTS5 hybrid recall, Hinglish, Stop hook honesty, 55-example eval."""

from __future__ import annotations

import json
from pathlib import Path

from chronohmg import MemoryOS
from chronohmg.daemon.hooks import handle_stop
from chronohmg.defaults import RuleExtractor

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "extraction_eval.json"


def test_phase3_reported_extraction_and_recall_bugs(tmp_path: Path):
    with MemoryOS(db_path=str(tmp_path / "p3.db")) as mem:
        # 1. Previously dropped constraints, bug locations, and next steps MUST be activated!
        for txt in (
            "Don't touch the payments module.",
            "The login bug is in auth.py line 88.",
            "The next thing to do is add a rotation test.",
            "hum database ke liye MongoDB use karte hain.",
        ):
            r = mem.ingest(txt, scope="repo:p3")
            assert any(a.status == "activated" for a in r.actions), f"Expected activated for {txt!r}, got {r.actions}"

        # 2. Narrative "never" must NOT be promoted as a standing rule!
        r_neg = mem.ingest("I never got the chance to run the migration.", scope="repo:p3")
        assert all(a.status != "activated" for a in r_neg.actions), f"Should NOT activate narrative never: {r_neg.actions}"

        # 3. Package manager concept/FTS5 hybrid recall
        mem.ingest("We use pnpm, not npm.", scope="repo:p3")
        rec_pm = mem.recall("what package manager?", scope="repo:p3")
        assert not rec_pm.bypassed and "pnpm" in rec_pm.context

        # 4. Hinglish MongoDB fact is recallable via English query
        rec_db = mem.recall("What database do we use?", scope="repo:p3")
        assert "MongoDB" in rec_db.context


def test_stop_hook_counts_only_actually_stored_items(tmp_path: Path):
    db = tmp_path / "stop.db"
    # Pre-seed DB so embedded fallback executes real MemoryOS.ingest()
    with MemoryOS(db_path=str(db)):
        pass

    payload = json.dumps(
        {
            "last_assistant_message": "\n".join(
                [
                    "I never got the chance to run the migration.",
                    "Always run pytest -q before merging.",
                    "Decided to keep API responses as RFC 7807 JSON.",
                    "Haha grabbed a cup of chai and noticed the nice weather.",
                ]
            )
        }
    )
    res = handle_stop(
        daemon_url="http://127.0.0.1:9",
        db_path=str(db),
        payload_text=payload,
        cwd=str(tmp_path),
        timeout=0.2,
    )
    assert res["ok"] is True
    with MemoryOS(db_path=str(db)) as mem:
        stored_total = len(mem.list_nodes(state=None, limit=100))
    # Honest invariant: reported ingested count MUST match actual stored actions (never over-count dropped!)
    assert res["ingested"] == stored_total
    assert res["ingested"] >= 1
    assert res["ingested"] < 3 or stored_total == 3


def test_extraction_heldout_eval_set_reports_precision_and_recall():
    examples = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert len(examples) >= 50
    ext = RuleExtractor()
    tp = fp = fn = tn = 0
    misses: list[str] = []
    false_pos: list[str] = []

    for ex in examples:
        drafts = ext.extract(ex["text"], "repo:eval")
        # Mirrors MemoryOS admission gate (salience >= 0.75 with Z=0.5 projection crosses theta_I=0.75)
        predicted_keep = any(d.salience >= 0.75 for d in drafts)
        if ex["keep"] and predicted_keep:
            tp += 1
        elif ex["keep"] and not predicted_keep:
            fn += 1
            misses.append(f"[{ex['tag']}] {ex['text']}")
        elif not ex["keep"] and predicted_keep:
            fp += 1
            false_pos.append(f"[{ex['tag']}] {ex['text']}")
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    print(f"\nEval (n={len(examples)}): TP={tp} FP={fp} FN={fn} TN={tn} | Precision={precision:.3f} Recall={recall:.3f}")
    if misses:
        print("Misses:", misses)
    if false_pos:
        print("False Positives:", false_pos)
    assert precision >= 0.90, f"Precision too low ({precision:.3f}): FP={false_pos}"
    assert recall >= 0.90, f"Recall too low ({recall:.3f}): FN={misses}"
