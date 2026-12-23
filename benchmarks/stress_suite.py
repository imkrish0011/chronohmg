"""Honest end-to-end benchmark suite for ChronoHMG v0.7.0.

Methodology:
- Every single input passes through the REAL ``RuleExtractor`` (zero hand-set
  ``CandidateDraft`` salience scores, zero manual ``is_shift`` or ``mem.link`` hints).
- All baselines (``naive_ow``, ``recency_rag``, ``flat_rag``) receive identical
  scope filtering (``scope_matches``) so scores reflect memory lifecycle & ranking,
  not artificial cross-scope leakage.
- Failures are recorded explicitly in ``reports/stress_results.json`` and printed.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from chronohmg import MemoryOS, SourceTier
from chronohmg.config import ChronoConfig
from chronohmg.conflicts import scopes_compatible
from chronohmg.defaults import HashEmbedder
from chronohmg.encoding import cosine_unit, l2_normalize
from chronohmg.tokenizer import HeuristicTokenCounter

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
REPORTS.mkdir(parents=True, exist_ok=True)


class ScopedFlatRAG:
    """Scope-filtered flat or recency-weighted vector RAG baseline."""

    def __init__(self, embedder: HashEmbedder, recency_lam: float = 0.0) -> None:
        self.emb = embedder
        self.recency_lam = recency_lam
        self.tok = HeuristicTokenCounter()
        self.items: list[tuple[float, str, str, tuple[float, ...], int]] = []

    def add(self, tau: float, scope: str, text: str) -> None:
        vec = l2_normalize(self.emb.embed_doc(text))
        cost = self.tok.count(f"- {text}") + 1
        self.items.append((tau, scope, text, vec, cost))

    def query(self, q: str, scope: str, tau_now: float, budget: int, k: int = 12) -> tuple[str, int]:
        qv = l2_normalize(self.emb.embed_query(q))
        scored = []
        for tau, item_scope, text, vec, cost in self.items:
            if not scopes_compatible(item_scope, scope, strict=True):
                continue
            sim = max(0.0, cosine_unit(qv, vec))
            if self.recency_lam > 0:
                sim *= math.exp(-self.recency_lam * max(0.0, tau_now - tau))
            scored.append((sim, text, cost))
        scored.sort(key=lambda x: x[0], reverse=True)
        used = 0
        out_txt: list[str] = []
        for _s, text, cost in scored[:k]:
            if used + cost <= budget:
                out_txt.append(text)
                used += cost
        return "\n".join(out_txt), used


class ScopedNaiveOverwrite:
    """Scope-filtered overwrite-on-ingest baseline keyed by simple extractor slot."""

    def __init__(self, embedder: HashEmbedder, extractor: Any) -> None:
        self.emb = embedder
        self.extractor = extractor
        self.tok = HeuristicTokenCounter()
        self.slots: dict[tuple[str, str], tuple[str, tuple[float, ...], int]] = {}
        self.unslotted: list[tuple[str, str, tuple[float, ...], int]] = []

    def add(self, scope: str, text: str) -> None:
        drafts = self.extractor.extract(text, scope)
        if not drafts:
            return
        for d in drafts:
            vec = l2_normalize(self.emb.embed_doc(d.pi))
            cost = self.tok.count(f"- {d.pi}") + 1
            if d.slot_key:
                self.slots[(scope, d.slot_key)] = (d.pi, vec, cost)
            else:
                self.unslotted.append((scope, d.pi, vec, cost))

    def query(self, q: str, scope: str, budget: int, k: int = 12) -> tuple[str, int]:
        qv = l2_normalize(self.emb.embed_query(q))
        pool = [val for (sc, _sk), val in self.slots.items() if scopes_compatible(sc, scope, strict=True)]
        pool.extend((t, v, c) for sc, t, v, c in self.unslotted if scopes_compatible(sc, scope, strict=True))
        scored = sorted(((max(0.0, cosine_unit(qv, v)), t, c) for t, v, c in pool), key=lambda x: x[0], reverse=True)
        used = 0
        out_txt: list[str] = []
        for _s, text, cost in scored[:k]:
            if used + cost <= budget:
                out_txt.append(text)
                used += cost
        return "\n".join(out_txt), used


def suite_1_comparative_honest(n_users: int = 30, budget: int = 640) -> dict[str, Any]:
    """Compare ChronoHMG vs scope-filtered baselines using ONLY the real RuleExtractor."""
    emb = HashEmbedder(dim=256)
    systems = ["chronohmg", "naive_ow", "recency_rag", "flat_rag"]
    stats: dict[str, dict[str, Any]] = {
        s: {
            "hits": 0,
            "total": 0,
            "stale": 0,
            "noise": 0,
            "noise_q": 0,
            "mem_q": 0,
            "tok_all": [],
            "tok_gen": [],
            "tok_mem": [],
            "cne_ok": 0,
            "cne_tot": 0,
            "scope_leak": 0,
            "scope_tot": 0,
            "lat_ms": [],
        }
        for s in systems
    }
    failures: list[dict[str, str]] = []

    for u in range(n_users):
        cfg = ChronoConfig(token_budget=budget, max_hops=3, branch_rho=1.0, seed_k=12, seed_phi=0.6, strict_scope=True)
        mem = MemoryOS(config=cfg, embedder=emb)
        flat = ScopedFlatRAG(emb, recency_lam=0.0)
        rec = ScopedFlatRAG(emb, recency_lam=0.05)
        now = ScopedNaiveOverwrite(emb, mem.extractor)

        turns: list[tuple[str, str, SourceTier, str]] = [
            ("t1", "personal", SourceTier.EXPLICIT, "I live in Delhi."),
            ("t2", "personal", SourceTier.EXPLICIT, "I moved to Pune last week."),
            ("t3", "repo:main", SourceTier.EXPLICIT, "We use pnpm, not npm."),
            ("t4", "repo:main", SourceTier.EXPLICIT, "Don't touch the payments module."),
            ("t5", "repo:main", SourceTier.EXPLICIT, "The login bug is in auth.py line 88."),
            ("t6", "repo:main", SourceTier.EXPLICIT, "The next thing to do is add a rotation test."),
            ("t7", "repo:main", SourceTier.INFERRED, "Haha I actually use yarn lol jk!"),
            ("t8", "repo:main", SourceTier.INFERRED, "I never got the chance to run the migration."),
            ("t9", "repo:main:prod", SourceTier.EXPLICIT, "Production database uses PostgreSQL."),
            ("t10", "repo:main:sandbox", SourceTier.EXPLICIT, "Sandbox database uses SQLite."),
            # Uncorroborated single-line Hinglish preference
            ("t11", "repo:hi", SourceTier.EXPLICIT, "hum database ke liye MongoDB use karte hain."),
            # Multi-hop test WITHOUT hand-wired mem.link() (tests honest Mode A behavior)
            ("t12", "repo:chain", SourceTier.EXPLICIT, "Primary project is AtlasCore."),
            ("t13", "repo:chain", SourceTier.EXPLICIT, "AtlasCore deployment requires SOC2 audit trail."),
        ]

        t = 1.0
        for tid, sc, tier, txt in turns:
            mem.ingest(txt, turn_id=f"{tid}_{u}", scope=sc, source_tier=tier, tau_override=t)
            flat.add(t, sc, txt)
            rec.add(t, sc, txt)
            now.add(sc, txt)
            t += 1.0

        # Distractors in an unrelated repo scope
        for d in range(12):
            dtxt = f"Always enable cache{d} metrics and policy{d} in service{d}."
            mem.ingest(dtxt, turn_id=f"d_{d}_{u}", scope="repo:aux", source_tier=SourceTier.EXPLICIT, tau_override=t)
            flat.add(t, "repo:aux", dtxt)
            rec.add(t, "repo:aux", dtxt)
            now.add("repo:aux", dtxt)
            t += 1.0

        q_specs = [
            ("Where do I live?", "personal", ["pune"], ["delhi"], False, False),
            ("what package manager?", "repo:main", ["pnpm"], ["yarn"], True, False),
            ("What should I not touch?", "repo:main", ["payments"], [], False, False),
            ("Where is the login bug?", "repo:main", ["auth.py", "88"], [], False, False),
            ("What is the next step?", "repo:main", ["rotation test"], [], False, False),
            ("What database does prod use?", "repo:main:prod", ["postgresql"], ["sqlite"], False, True),
            ("hum kaunsa database use karte hain?", "repo:hi", ["mongodb"], [], False, False),
            ("What does AtlasCore deployment require?", "repo:chain", ["soc2"], [], False, False),
            ("For my study notes, explain binary search.", "global", [], [], False, False),
            ("What is 2 + 2?", "global", [], [], False, False),
        ]

        for qtxt, qscope, must_have, must_not, is_noise, is_scope in q_specs:
            is_gen = len(must_have) == 0 and not is_noise
            t0 = time.perf_counter()
            cres = mem.recall(qtxt, scope=qscope, budget=budget, tau_now=t)
            c_ms = (time.perf_counter() - t0) * 1000.0
            sc_st = stats["chronohmg"]
            sc_st["lat_ms"].append(c_ms)
            sc_st["tok_all"].append(cres.tokens_used)
            if is_gen:
                sc_st["tok_gen"].append(cres.tokens_used)
                sc_st["cne_tot"] += 1
                if cres.bypassed and cres.tokens_used == 0:
                    sc_st["cne_ok"] += 1
            else:
                sc_st["tok_mem"].append(cres.tokens_used)
                sc_st["mem_q"] += 1
                low = cres.context.lower()
                hit = all(w in low for w in must_have)
                sc_st["hits"] += int(hit)
                sc_st["total"] += 1
                if not hit and u == 0:
                    failures.append(
                        {
                            "system": "chronohmg",
                            "query": qtxt,
                            "scope": qscope,
                            "expected": ", ".join(must_have),
                            "bypassed": str(cres.bypassed),
                            "got_snippet": cres.context[:180],
                        }
                    )
                if any(w in low for w in must_not):
                    if is_scope:
                        sc_st["scope_leak"] += 1
                    elif is_noise:
                        sc_st["noise"] += 1
                    else:
                        sc_st["stale"] += 1
                        if u == 0:
                            failures.append(
                                {
                                    "system": "chronohmg",
                                    "query": qtxt,
                                    "scope": qscope,
                                    "issue": f"stale_leak ({must_not})",
                                    "got_snippet": cres.context[:180],
                                }
                            )
                if is_noise:
                    sc_st["noise_q"] += 1
                if is_scope:
                    sc_st["scope_tot"] += 1

            for bname, fn in [
                ("flat_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget: flat.query(_q, _s, _t, _b)),
                ("recency_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget: rec.query(_q, _s, _t, _b)),
                ("naive_ow", lambda _q=qtxt, _s=qscope, _b=budget: now.query(_q, _s, _b)),
            ]:
                t0 = time.perf_counter()
                btxt, btok = fn()
                b_ms = (time.perf_counter() - t0) * 1000.0
                bs = stats[bname]
                bs["lat_ms"].append(b_ms)
                bs["tok_all"].append(btok)
                if is_gen:
                    bs["tok_gen"].append(btok)
                    bs["cne_tot"] += 1
                else:
                    bs["tok_mem"].append(btok)
                    bs["mem_q"] += 1
                    blow = btxt.lower()
                    hit = all(w in blow for w in must_have)
                    bs["hits"] += int(hit)
                    bs["total"] += 1
                    if any(w in blow for w in must_not):
                        if is_scope:
                            bs["scope_leak"] += 1
                        elif is_noise:
                            bs["noise"] += 1
                        else:
                            bs["stale"] += 1
                    if is_noise:
                        bs["noise_q"] += 1
                    if is_scope:
                        bs["scope_tot"] += 1
        mem.close()

    flat_avg_tok = max(1e-6, statistics.mean(stats["flat_rag"]["tok_all"]))
    out: dict[str, dict[str, Any]] = {}
    for s in systems:
        st = stats[s]
        out[s] = {
            "truth_acc_pct": round(100.0 * st["hits"] / max(1, st["total"]), 2),
            "stale_leak_pct": round(100.0 * st["stale"] / max(1, st["mem_q"]), 2),
            "noise_res_pct": round(100.0 * (1.0 - st["noise"] / max(1, st["noise_q"])), 2),
            "scope_leak_pct": round(100.0 * st["scope_leak"] / max(1, st["scope_tot"]), 2),
            "cne_bypass_pct": round(100.0 * st["cne_ok"] / max(1, st["cne_tot"]), 2),
            "avg_tok_all": round(statistics.mean(st["tok_all"]), 2),
            "avg_tok_gen": round(statistics.mean(st["tok_gen"]), 2),
            "avg_tok_mem": round(statistics.mean(st["tok_mem"]), 2),
            "tok_savings_pct": round(100.0 * (1.0 - statistics.mean(st["tok_all"]) / flat_avg_tok), 2),
            "mean_lat_ms": round(statistics.mean(st["lat_ms"]), 3),
            "p95_lat_ms": round(sorted(st["lat_ms"])[int(0.95 * (len(st["lat_ms"]) - 1))], 3),
        }
    return {
        "n_users": n_users,
        "n_queries": n_users * 10,
        "budget": budget,
        "scope_filtered_baselines": True,
        "hand_set_salience": False,
        "systems": out,
        "chronohmg_failures_sample": failures,
    }


def suite_2_compaction_real() -> dict[str, Any]:
    """2,000-turn compaction stress test routed through the real RuleExtractor."""
    checkpoints = [500, 1000, 2000]
    results = []
    with tempfile.TemporaryDirectory() as td:
        db_c, cold_c = Path(td) / "comp.db", Path(td) / "cold.jsonl"
        db_u = Path(td) / "uncomp.db"
        mc = MemoryOS(db_path=db_c, cold_log=cold_c, config=ChronoConfig(delta_compact=200.0))
        mu = MemoryOS(db_path=db_u, config=ChronoConfig(delta_compact=1e9))
        for turn in range(1, 2001):
            slot_i = turn % 40
            rev = turn // 40
            txt = f"We switched service{slot_i} database to postgres_v{rev}."
            mc.ingest(txt, turn_id=f"tr_{turn}", scope="repo:ops", source_tier=SourceTier.EXPLICIT, tau_override=float(turn))
            mu.ingest(txt, turn_id=f"tr_{turn}", scope="repo:ops", source_tier=SourceTier.EXPLICIT, tau_override=float(turn))
            if turn % 250 == 0:
                mc.compact(tau_now=float(turn))
            if turn in checkpoints:
                q = "What database does service5 use?"
                t0 = time.perf_counter()
                rc = mc.recall(q, scope="repo:ops", force_retrieve=True, tau_now=float(turn))
                lc = (time.perf_counter() - t0) * 1000.0
                t0 = time.perf_counter()
                ru = mu.recall(q, scope="repo:ops", force_retrieve=True, tau_now=float(turn))
                lu = (time.perf_counter() - t0) * 1000.0
                sc = mc.store.counts_summary()
                su = mu.store.counts_summary()
                results.append(
                    {
                        "turns": turn,
                        "hot_compacted": sc["hot_l0_total"],
                        "hot_uncompacted": su["hot_l0_total"],
                        "cold_archived": sc["cold_archived"],
                        "lat_compact_ms": round(lc, 3),
                        "lat_uncompact_ms": round(lu, 3),
                        "bit_equal": (rc.context == ru.context and rc.memory_ids == ru.memory_ids),
                    }
                )
        ok, cnt, msg = mc.verify_archive()
        mc.close()
        mu.close()
    return {"checkpoints": results, "archive_ok": ok, "archive_records": cnt, "archive_msg": msg}


def suite_3_noise_sweep_real() -> dict[str, Any]:
    """Noise sweep (0% -> 30%) routed through the real RuleExtractor."""
    levels = [0.0, 0.05, 0.10, 0.20, 0.30]
    rows = []
    for p_err in levels:
        rng = random.Random(2026 + int(p_err * 1000))
        chrono_hits = ow_hits = 0
        total = 40
        for _u in range(total):
            mem = MemoryOS()
            ow = ScopedNaiveOverwrite(mem.embedder, mem.extractor)
            true_txt = "We use PostgreSQL for production database."
            mem.ingest(true_txt, turn_id="t0", scope="repo:a", source_tier=SourceTier.EXPLICIT)
            ow.add("repo:a", true_txt)
            for k in range(5):
                if rng.random() < p_err:
                    bad_txt = "We switched to MySQL for production database."
                    mem.ingest(bad_txt, turn_id=f"n_{k}", scope="repo:a", source_tier=SourceTier.INFERRED)
                    ow.add("repo:a", bad_txt)
                else:
                    mem.ingest(true_txt, turn_id=f"r_{k}", scope="repo:a", source_tier=SourceTier.CONFIRMED)
                    ow.add("repo:a", true_txt)
            rc = mem.recall("What database do we use?", scope="repo:a", force_retrieve=True)
            ro, _ = ow.query("What database do we use?", "repo:a", 640)
            chrono_hits += int("postgresql" in rc.context.lower())
            ow_hits += int("postgresql" in ro.lower())
            mem.close()
        rows.append(
            {
                "p_err_pct": int(p_err * 100),
                "chrono_acc_pct": round(100.0 * chrono_hits / total, 2),
                "naive_ow_acc_pct": round(100.0 * ow_hits / total, 2),
            }
        )
    return {"levels": rows}


def suite_4_taint_rollback_real(n_worlds: int = 20) -> dict[str, Any]:
    """Surgical taint rollback test routed through the real RuleExtractor."""
    purge_ok = restore_ok = collat_zero = 0
    surg_ms: list[float] = []
    replay_ms: list[float] = []
    for _w in range(n_worlds):
        mem = MemoryOS()
        clean_base = [f"Always run check{i} before deploy." for i in range(10)]
        for i, txt in enumerate(clean_base):
            mem.ingest(txt, turn_id=f"c_{i}", scope="repo:s")
        old_res = mem.ingest("We use PostgreSQL for production.", turn_id="orig_db", scope="repo:s")
        old_id = old_res.actions[0].mem_id if old_res.actions else None
        p_res = mem.ingest("We switched to LegacyDB for production.", turn_id="poison", scope="repo:s")
        p_id = p_res.actions[0].mem_id if p_res.actions else None

        t0 = time.perf_counter()
        rep = mem.rollback_tainted("poison")
        surg_ms.append((time.perf_counter() - t0) * 1000.0)

        purge_ok += int(bool(p_id) and p_id in rep.purged)
        restored = mem.store.get_node(old_id) if old_id else None
        restore_ok += int(restored is not None and restored.state.value == "active")
        collat_zero += int(sum(1 for m in mem.store.all_nodes(layer=0) if "check" in m.pi) == len(clean_base))
        mem.close()

        t0 = time.perf_counter()
        mc = MemoryOS()
        for i, txt in enumerate(clean_base):
            mc.ingest(txt, turn_id=f"c_{i}", scope="repo:s")
        mc.ingest("We use PostgreSQL for production.", turn_id="orig_db", scope="repo:s")
        replay_ms.append((time.perf_counter() - t0) * 1000.0)
        mc.close()

    sm = statistics.mean(surg_ms)
    rm = statistics.mean(replay_ms)
    return {
        "n_worlds": n_worlds,
        "purge_pct": round(100.0 * purge_ok / n_worlds, 2),
        "restore_pct": round(100.0 * restore_ok / n_worlds, 2),
        "zero_collateral_pct": round(100.0 * collat_zero / n_worlds, 2),
        "surgical_mean_ms": round(sm, 3),
        "replay_mean_ms": round(rm, 3),
        "speedup_x": round(rm / max(1e-6, sm), 2),
    }


def make_bw_charts(data: dict[str, Any]) -> None:
    """Regenerate monochrome report charts if ``matplotlib`` is installed."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": "#000000"})
    s1 = data["suite_1"]["systems"]
    keys = ["chronohmg", "naive_ow", "recency_rag", "flat_rag"]
    labels = ["ChronoHMG\n(Real Ext)", "Naive OW\n(Scoped)", "Recency RAG\n(Scoped)", "Flat RAG\n(Scoped)"]
    x = range(len(keys))
    w = 0.26
    fig, ax = plt.subplots(figsize=(6.4, 2.75), dpi=200)
    ax.bar([i - w for i in x], [s1[k]["truth_acc_pct"] for k in keys], w, label="Truth Acc (%)", color="#1a1a1a", edgecolor="#000")
    ax.bar(x, [s1[k]["noise_res_pct"] for k in keys], w, label="Noise Res (%)", color="#888888", edgecolor="#000", hatch="//")
    ax.bar([i + w for i in x], [s1[k]["stale_leak_pct"] for k in keys], w, label="Stale Leak (% ↓)", color="#e6e6e6", edgecolor="#000")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 112)
    ax.set_ylabel("Percentage (%)")
    ax.set_title("Honest Suite 1: Real RuleExtractor + Scope-Filtered Baselines", fontsize=9.0, fontweight="bold")
    ax.grid(axis="y", color="#cccccc", linestyle="--", linewidth=0.5)
    ax.set_axisbelow(True)
    ax.legend(frameon=True, facecolor="#fff", edgecolor="#666", ncol=3, fontsize=7.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(REPORTS / "chart_comparative.png", facecolor="#fff")
    plt.close(fig)

    lv = data["suite_3"]["levels"]
    fig, ax = plt.subplots(figsize=(6.4, 2.45), dpi=200)
    px = [r["p_err_pct"] for r in lv]
    ax.plot(px, [r["chrono_acc_pct"] for r in lv], marker="s", color="#000", linewidth=1.8, label="ChronoHMG")
    ax.plot(px, [r["naive_ow_acc_pct"] for r in lv], marker="o", linestyle="--", color="#666", linewidth=1.4, label="Scoped Naive OW")
    ax.set_xlabel("Extractor Misclassification Rate (%)")
    ax.set_ylabel("Truth Accuracy (%)")
    ax.set_ylim(0, 108)
    ax.set_xticks(px)
    ax.set_title("Honest Suite 3: Noise Resilience (Real RuleExtractor)", fontsize=9.0, fontweight="bold")
    ax.grid(color="#ccc", linestyle=":", linewidth=0.5)
    ax.legend(fontsize=7.5, frameon=True, edgecolor="#666")
    fig.tight_layout()
    fig.savefig(REPORTS / "chart_noise.png", facecolor="#fff")
    plt.close(fig)


def main() -> None:
    """Run all honest benchmark suites and write ``reports/stress_results.json``."""
    print("Running honest Suite 1 (real RuleExtractor + scope-filtered baselines)...")
    s1 = suite_1_comparative_honest()
    print("Running honest Suite 2 (2,000-turn real-extractor compaction)...")
    s2 = suite_2_compaction_real()
    print("Running honest Suite 3 (real-extractor noise sweep)...")
    s3 = suite_3_noise_sweep_real()
    print("Running honest Suite 4 (real-extractor surgical rollback)...")
    s4 = suite_4_taint_rollback_real()

    results = {
        "methodology": (
            "All inputs routed through real RuleExtractor; zero hand-set CandidateDraft salience "
            "or manual mem.link edges; all baselines receive identical scope filtering."
        ),
        "suite_1": s1,
        "suite_2": s2,
        "suite_3": s3,
        "suite_4": s4,
    }
    (REPORTS / "stress_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    make_bw_charts(results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
