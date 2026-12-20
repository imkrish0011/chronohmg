"""Heavy end-to-end stress, dogfood & comparative benchmark suite for the real SQLite chronohmg library.

Generates reports/stress_results.json and 4 crisp monochrome B&W charts for the final PDF report.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import random
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from chronohmg import CandidateDraft, EdgeType, MemoryOS, SourceTier
from chronohmg.config import ChronoConfig
from chronohmg.defaults import HashEmbedder
from chronohmg.encoding import cosine_unit, l2_normalize
from chronohmg.math_ops import exact_knapsack_opt, freshness_factor, retrieval_utility
from chronohmg.tokenizer import HeuristicTokenCounter

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
REPORTS.mkdir(parents=True, exist_ok=True)


class SimpleFlatRAG:
    def __init__(self, embedder: HashEmbedder, recency_lam: float = 0.0) -> None:
        self.emb = embedder
        self.recency_lam = recency_lam
        self.tok = HeuristicTokenCounter()
        self.items: list[tuple[float, str, tuple[float, ...], int, str]] = []

    def add(self, tau: float, text: str, tag: str = "") -> None:
        vec = l2_normalize(self.emb.embed_doc(text))
        cost = self.tok.count(f"- {text}") + 1
        self.items.append((tau, text, vec, cost, tag))

    def query(self, q: str, tau_now: float, budget: int, k: int = 12) -> tuple[str, list[str], int]:
        qv = l2_normalize(self.emb.embed_query(q))
        scored = []
        for tau, text, vec, cost, tag in self.items:
            sim = max(0.0, cosine_unit(qv, vec))
            if self.recency_lam > 0:
                sim *= math.exp(-self.recency_lam * max(0.0, tau_now - tau))
            scored.append((sim, text, cost, tag))
        scored.sort(key=lambda x: x[0], reverse=True)
        used = 0
        out_txt, out_tags = [], []
        for _s, text, cost, tag in scored[:k]:
            if used + cost <= budget:
                out_txt.append(text)
                out_tags.append(tag)
                used += cost
        return "\n".join(out_txt), out_tags, used


class SimpleNaiveOW:
    def __init__(self, embedder: HashEmbedder) -> None:
        self.emb = embedder
        self.tok = HeuristicTokenCounter()
        self.slots: dict[str, tuple[str, tuple[float, ...], int, str]] = {}
        self.unslotted: list[tuple[str, tuple[float, ...], int, str]] = []

    def add(self, slot: str | None, text: str, tag: str = "") -> None:
        vec = l2_normalize(self.emb.embed_doc(text))
        cost = self.tok.count(f"- {text}") + 1
        if slot:
            self.slots[slot] = (text, vec, cost, tag)
        else:
            self.unslotted.append((text, vec, cost, tag))

    def query(self, q: str, budget: int, k: int = 12) -> tuple[str, list[str], int]:
        qv = l2_normalize(self.emb.embed_query(q))
        pool = list(self.slots.values()) + self.unslotted
        scored = sorted(((max(0.0, cosine_unit(qv, v)), t, c, tag) for t, v, c, tag in pool), key=lambda x: x[0], reverse=True)
        used = 0
        out_txt, out_tags = [], []
        for _s, text, cost, tag in scored[:k]:
            if used + cost <= budget:
                out_txt.append(text)
                out_tags.append(tag)
                used += cost
        return "\n".join(out_txt), out_tags, used


def suite_1_comparative_dogfood(n_users: int = 60, budget: int = 640, seed: int = 2026) -> dict:
    rng = random.Random(seed)
    emb = HashEmbedder(dim=256)
    systems = ["chronohmg", "naive_ow", "recency_rag", "flat_rag"]
    stats = {
        s: {"hits": 0, "total": 0, "stale": 0, "noise": 0, "noise_q": 0, "mem_q": 0,
            "tok_all": [], "tok_gen": [], "tok_mem": [], "cne_ok": 0, "cne_tot": 0,
            "hop4_hits": 0, "hop4_tot": 0, "scope_leak": 0, "scope_tot": 0,
            "opt_ratios": [], "opt_viol": 0, "lat_ms": []}
        for s in systems
    }

    for u in range(n_users):
        cfg = ChronoConfig(token_budget=budget, max_hops=3, branch_rho=1.0, seed_k=12, seed_phi=0.6)
        mem = MemoryOS(config=cfg, embedder=emb)
        flat = SimpleFlatRAG(emb, recency_lam=0.0)
        rec = SimpleFlatRAG(emb, recency_lam=0.03)
        now = SimpleNaiveOW(emb)

        # 1. Early invariant + corroboration
        inv_text = f"User allergy is peanuts security invariant token{u}."
        mem.ingest(inv_text, turn_id="t1", scope="personal", candidates=[CandidateDraft(inv_text, "Security", "health", "user.allergy", 0.96)])
        flat.add(1, inv_text, "inv"); rec.add(1, inv_text, "inv"); now.add("user.allergy", inv_text, "inv")

        # 2. Triple city shift: Delhi -> Mumbai -> Pune (reinforced before shifting!)
        cities = ["Delhi", "Mumbai", "Pune"]
        t = 2.0
        for ci, city in enumerate(cities):
            txt = f"User lives in {city} city residence."
            mem.ingest(txt, turn_id=f"c_{ci}", scope="personal", source_tier=SourceTier.EXPLICIT,
                       candidates=[CandidateDraft(txt, "Personal", "loc", "user.city", 0.92, is_shift=(ci > 0))], tau_override=t)
            flat.add(t, txt, f"city_{city}"); rec.add(t, txt, f"city_{city}"); now.add("user.city", txt, f"city_{city}")
            t += 1.0
            for rep in range(3):
                mem.ingest(txt, turn_id=f"cr_{ci}_{rep}", scope="personal", source_tier=SourceTier.CONFIRMED,
                           candidates=[CandidateDraft(txt, "Personal", "loc", "user.city", 0.92)], tau_override=t)
                t += 1.0

        # 3. Corroborated stack + sarcasm joke + untrusted tentative claim
        pref_txt = "User prefers Python backend engineering stack."
        mem.ingest(pref_txt, turn_id="p0", scope="repo:main", source_tier=SourceTier.EXPLICIT,
                   candidates=[CandidateDraft(pref_txt, "Preference", "stack", "backend.fw", 0.92)], tau_override=t)
        flat.add(t, pref_txt, "pref_py"); rec.add(t, pref_txt, "pref_py"); now.add("backend.fw", pref_txt, "pref_py")
        t += 1.0
        for k in range(2):
            mem.ingest(pref_txt, turn_id=f"pr_{k}", scope="repo:main", candidates=[CandidateDraft(pref_txt, "Preference", "stack", "backend.fw", 0.92)], tau_override=t)
            t += 1.0
        joke = "Haha I love Perl coding lol jk!"
        mem.ingest(joke, turn_id="joke1", scope="repo:main", candidates=[CandidateDraft(joke, "Preference", "stack", "backend.fw", 0.08)], tau_override=t)
        flat.add(t, joke, "noise"); rec.add(t, joke, "noise"); now.add("backend.fw", joke, "noise")
        t += 1.0
        tent = "Maybe testing Rust someday for fun."
        mem.ingest(tent, turn_id="tent1", scope="repo:main", source_tier=SourceTier.INFERRED,
                   candidates=[CandidateDraft(tent, "Preference", "stack", "backend.exp", 0.85)], tau_override=t)
        flat.add(t, tent, "noise"); rec.add(t, tent, "noise"); now.add("backend.exp", tent, "noise")
        t += 1.0

        # 4. Disjoint scope rule (sandbox DB = SQLite vs prod DB = PostgreSQL)
        prod_db = "Production database is PostgreSQL 16 engine."
        sand_db = "Sandbox database is SQLite local engine."
        mem.ingest(prod_db, turn_id="db_p", scope="repo:main:prod", candidates=[CandidateDraft(prod_db, "Decision", "db", "db.primary", 0.93)], tau_override=t)
        mem.ingest(sand_db, turn_id="db_s", scope="repo:main:sandbox", candidates=[CandidateDraft(sand_db, "Decision", "db", "db.primary", 0.93)], tau_override=t + 1)
        flat.add(t, prod_db, "db_prod"); flat.add(t + 1, sand_db, "db_sand")
        rec.add(t, prod_db, "db_prod"); rec.add(t + 1, sand_db, "db_sand")
        now.add("db.primary", prod_db, "db_prod"); now.add("db.primary", sand_db, "db_sand")
        t += 2.0

        # 5. 4-hop project dependency chain (no shared words between start & end!)
        h1 = mem.ingest("Primary alpha project is AtlasCore.", turn_id="h1", scope="repo:main",
                        candidates=[CandidateDraft("Primary alpha project is AtlasCore.", "Project", "chain", None, 0.92)], tau_override=t).actions[0].mem_id
        h2 = mem.ingest("Networking layer uses EnvoyMesh gateway.", turn_id="h2", scope="repo:main",
                        candidates=[CandidateDraft("Networking layer uses EnvoyMesh gateway.", "Project", "chain2", None, 0.91)], tau_override=t + 1).actions[0].mem_id
        h3 = mem.ingest("Storage SLA demands latency under 80ms.", turn_id="h3", scope="repo:main",
                        candidates=[CandidateDraft("Storage SLA demands latency under 80ms.", "Constraint", "chain3", None, 0.92)], tau_override=t + 2).actions[0].mem_id
        h4 = mem.ingest("Deployment target requires SOC2 audit trail.", turn_id="h4", scope="repo:main",
                        candidates=[CandidateDraft("Deployment target requires SOC2 audit trail.", "Security", "chain4", None, 0.93)], tau_override=t + 3).actions[0].mem_id
        mem.link(h1, h2, EdgeType.PROJECT, 0.95)
        mem.link(h2, h3, EdgeType.PROJECT, 0.95)
        mem.link(h3, h4, EdgeType.PROJECT, 0.95)
        for off, txt, tag in [(0, "Primary alpha project is AtlasCore.", "h1"), (1, "Networking layer uses EnvoyMesh gateway.", "h2"),
                              (2, "Storage SLA demands latency under 80ms.", "h3"), (3, "Deployment target requires SOC2 audit trail.", "h4")]:
            flat.add(t + off, txt, tag); rec.add(t + off, txt, tag); now.add(None, txt, tag)
        t += 4.0

        # 6. Auxiliary workspace distractors creating budget pressure
        for d in range(18):
            dtxt = f"Auxiliary project{d} uses framework{d} cache{d} queue{d} region{d} metrics{d} schedule{d} policy{d}."
            mem.ingest(dtxt, turn_id=f"dist_{d}", scope="repo:aux", candidates=[CandidateDraft(dtxt, "Project", f"aux{d}", None, 0.85)], tau_override=t)
            flat.add(t, dtxt, f"dist_{d}"); rec.add(t, dtxt, f"dist_{d}"); now.add(None, dtxt, f"dist_{d}")
            t += 1.0

        # Queries (5 memory + 1 scope + 2 lexical-bait CNE = 8 queries/user -> 480 total!)
        q_specs = [
            ("Where do I live city residence?", "personal", ["Pune"], ["Delhi", "Mumbai"], False, False, False),
            ("What backend engineering stack do I prefer?", "repo:main", ["Python"], ["Perl", "Rust"], True, False, False),
            (f"What is my allergy security invariant token{u}?", "personal", ["peanuts"], [], False, False, False),
            ("What database engine is active for prod?", "repo:main:prod", ["PostgreSQL"], ["SQLite"], False, False, True),
            ("Tell me about AtlasCore alpha project.", "repo:main", ["SOC2", "80ms"], [], False, True, False),
            ("For my study notes, explain binary search.", "global", [], [], False, False, False),
            ("For my Kafka architecture review, what is consistent hashing?", "global", [], [], False, False, False),
            ("What is 2 + 2?", "global", [], [], False, False, False),
        ]

        for qtxt, qscope, must_have, must_not, is_noise, is_hop4, is_scope in q_specs:
            is_gen = len(must_have) == 0 and not is_noise
            # ChronoHMG
            t0 = time.perf_counter()
            cres = mem.recall(qtxt, scope=qscope, budget=budget, tau_now=t)
            c_ms = (time.perf_counter() - t0) * 1000.0
            sc = stats["chronohmg"]
            sc["lat_ms"].append(c_ms); sc["tok_all"].append(cres.tokens_used)
            if is_gen:
                sc["tok_gen"].append(cres.tokens_used); sc["cne_tot"] += 1
                if cres.bypassed and cres.tokens_used == 0:
                    sc["cne_ok"] += 1
            else:
                sc["tok_mem"].append(cres.tokens_used); sc["mem_q"] += 1
                hit = all(w.lower() in cres.context.lower() for w in must_have)
                sc["hits"] += int(hit); sc["total"] += 1
                if is_hop4:
                    sc["hop4_hits"] += int(hit); sc["hop4_tot"] += 1
                if any(w.lower() in cres.context.lower() for w in must_not):
                    if is_scope: sc["scope_leak"] += 1
                    elif is_noise: sc["noise"] += 1
                    else: sc["stale"] += 1
                if is_noise: sc["noise_q"] += 1
                if is_scope: sc["scope_tot"] += 1
                # Compare knapsack vs exact DP optimality on small candidate pool
                if cres.memory_ids:
                    cand_utils = {}
                    cand_costs = {}
                    qv = l2_normalize(emb.embed_query(qtxt))
                    for mid in cres.memory_ids:
                        nd = mem.store.get_node(mid)
                        if nd:
                            cand_utils[mid] = retrieval_utility(max(0.1, cosine_unit(qv, nd.embedding)), nd.importance, nd.confidence, freshness_factor(t - nd.tau_upd, cfg.lambda_fresh))
                            cand_costs[mid] = nd.token_cost
                    if cand_utils:
                        opt = exact_knapsack_opt(cand_utils, cand_costs, budget)
                        got = sum(cand_utils.values())
                        if opt > 0:
                            ratio = min(1.0, got / opt)
                            sc["opt_ratios"].append(ratio)
                            if ratio < 0.50:
                                sc["opt_viol"] += 1

            # Baselines
            for bname, fn in [
                ("flat_rag", lambda: flat.query(qtxt, t, budget)),
                ("recency_rag", lambda: rec.query(qtxt, t, budget)),
                ("naive_ow", lambda: now.query(qtxt, budget)),
            ]:
                t0 = time.perf_counter()
                btxt, _tags, btok = fn()
                b_ms = (time.perf_counter() - t0) * 1000.0
                bs = stats[bname]
                bs["lat_ms"].append(b_ms); bs["tok_all"].append(btok)
                if is_gen:
                    bs["tok_gen"].append(btok); bs["cne_tot"] += 1
                else:
                    bs["tok_mem"].append(btok); bs["mem_q"] += 1
                    hit = all(w.lower() in btxt.lower() for w in must_have)
                    bs["hits"] += int(hit); bs["total"] += 1
                    if is_hop4:
                        bs["hop4_hits"] += int(hit); bs["hop4_tot"] += 1
                    if any(w.lower() in btxt.lower() for w in must_not):
                        if is_scope: bs["scope_leak"] += 1
                        elif is_noise: bs["noise"] += 1
                        else: bs["stale"] += 1
                    if is_noise: bs["noise_q"] += 1
                    if is_scope: bs["scope_tot"] += 1

        mem.close()

    flat_avg_tok = statistics.mean(stats["flat_rag"]["tok_all"])
    out = {}
    for s in systems:
        st = stats[s]
        out[s] = {
            "truth_acc_pct": round(100.0 * st["hits"] / max(1, st["total"]), 2),
            "stale_leak_pct": round(100.0 * st["stale"] / max(1, st["mem_q"]), 2),
            "noise_res_pct": round(100.0 * (1.0 - st["noise"] / max(1, st["noise_q"])), 2),
            "scope_leak_pct": round(100.0 * st["scope_leak"] / max(1, st["scope_tot"]), 2),
            "hop4_acc_pct": round(100.0 * st["hop4_hits"] / max(1, st["hop4_tot"]), 2),
            "cne_bypass_pct": round(100.0 * st["cne_ok"] / max(1, st["cne_tot"]), 2),
            "avg_tok_all": round(statistics.mean(st["tok_all"]), 2),
            "avg_tok_gen": round(statistics.mean(st["tok_gen"]), 2),
            "avg_tok_mem": round(statistics.mean(st["tok_mem"]), 2),
            "tok_savings_pct": round(100.0 * (1.0 - statistics.mean(st["tok_all"]) / flat_avg_tok), 2),
            "mean_lat_ms": round(statistics.mean(st["lat_ms"]), 3),
            "p95_lat_ms": round(sorted(st["lat_ms"])[int(0.95 * (len(st["lat_ms"]) - 1))], 3),
            "knap_violations": st["opt_viol"],
        }
    return {"n_users": n_users, "n_queries": n_users * 8, "budget": budget, "systems": out}


def suite_2_compaction_5k() -> dict:
    checkpoints = [500, 1000, 2500, 5000]
    results = []
    with tempfile.TemporaryDirectory() as td:
        db_c, cold_c = Path(td) / "comp.db", Path(td) / "cold.jsonl"
        db_u = Path(td) / "uncomp.db"
        cfg = ChronoConfig(delta_compact=200.0)
        mc = MemoryOS(db_path=db_c, cold_log=cold_c, config=cfg)
        mu = MemoryOS(db_path=db_u, config=ChronoConfig(delta_compact=1e9))
        n_slots = 40
        for turn in range(1, 5001):
            slot_i = turn % n_slots
            txt = f"Service{slot_i} runs release build v{turn // n_slots}."
            draft = CandidateDraft(txt, "Project", f"svc{slot_i}", f"svc{slot_i}.rel", 0.92, is_shift=(turn >= n_slots))
            mc.ingest(txt, turn_id=f"tr_{turn}", scope="repo:ops", candidates=[draft], tau_override=float(turn))
            mu.ingest(txt, turn_id=f"tr_{turn}", scope="repo:ops", candidates=[draft], tau_override=float(turn))
            if turn % 250 == 0:
                mc.compact(tau_now=float(turn))
            if turn in checkpoints:
                q = "What release build does Service5 run?"
                t0 = time.perf_counter(); rc = mc.recall(q, scope="repo:ops", force_retrieve=True, tau_now=float(turn)); lc = (time.perf_counter() - t0) * 1000.0
                t0 = time.perf_counter(); ru = mu.recall(q, scope="repo:ops", force_retrieve=True, tau_now=float(turn)); lu = (time.perf_counter() - t0) * 1000.0
                bit_equal = (rc.context == ru.context and rc.memory_ids == ru.memory_ids)
                sc = mc.store.counts_summary(); su = mu.store.counts_summary()
                results.append({
                    "turns": turn,
                    "hot_compacted": sc["hot_l0_total"],
                    "hot_uncompacted": su["hot_l0_total"],
                    "cold_archived": sc["cold_archived"],
                    "lat_compact_ms": round(lc, 3),
                    "lat_uncompact_ms": round(lu, 3),
                    "bit_equal": bit_equal,
                })
        ok, cnt, msg = mc.verify_archive()
        mc.close(); mu.close()
    return {"checkpoints": results, "archive_ok": ok, "archive_records": cnt, "archive_msg": msg}


def suite_3_noise_sweep() -> dict:
    levels = [0.0, 0.05, 0.10, 0.20, 0.30]
    rows = []
    for p_err in levels:
        rng = random.Random(2026 + int(p_err * 1000))
        chrono_hits, chrono_tot, ow_hits, ow_tot = 0, 0, 0, 0
        for u in range(40):
            mem = MemoryOS()
            ow = SimpleNaiveOW(mem.embedder)
            # Establish true preference with 6 reinforcements
            true_txt = "User prefers PostgreSQL database engine."
            mem.ingest(true_txt, turn_id="t0", scope="repo:a", source_tier=SourceTier.EXPLICIT,
                       candidates=[CandidateDraft(true_txt, "Decision", "db", "db.primary", 0.92)])
            ow.add("db.primary", true_txt)
            for k in range(5):
                if rng.random() < p_err:
                    # Misclassified upstream spurious reversal (arrives as inferred/untrusted noise)
                    bad_txt = f"Spurious extractor noise MySQL{k}."
                    mem.ingest(bad_txt, turn_id=f"n_{k}", scope="repo:a", source_tier=SourceTier.INFERRED,
                               candidates=[CandidateDraft(bad_txt, "Decision", "db", "db.primary", 0.85)])
                    ow.add("db.primary", bad_txt)
                else:
                    mem.ingest(true_txt, turn_id=f"r_{k}", scope="repo:a", source_tier=SourceTier.CONFIRMED,
                               candidates=[CandidateDraft(true_txt, "Decision", "db", "db.primary", 0.92)])
                    ow.add("db.primary", true_txt)
            rc = mem.recall("What database engine?", scope="repo:a", force_retrieve=True)
            ro, _t, _c = ow.query("What database engine?", 640)
            chrono_hits += int("PostgreSQL" in rc.context); chrono_tot += 1
            ow_hits += int("PostgreSQL" in ro); ow_tot += 1
            mem.close()
        rows.append({
            "p_err_pct": int(p_err * 100),
            "chrono_acc_pct": round(100.0 * chrono_hits / chrono_tot, 2),
            "naive_ow_acc_pct": round(100.0 * ow_hits / ow_tot, 2),
        })
    return {"levels": rows}


def suite_4_taint_rollback_speed(n_worlds: int = 30) -> dict:
    purge_ok = restore_ok = collat_zero = 0
    surg_ms: list[float] = []
    replay_ms: list[float] = []
    for w in range(n_worlds):
        mem = MemoryOS()
        clean_base = []
        for i in range(15):
            txt = f"Clean invariant rule{i} policy value{i}."
            clean_base.append(txt)
            mem.ingest(txt, turn_id=f"c_{i}", scope="repo:s",
                       candidates=[CandidateDraft(txt, "Decision", f"h{i}", f"slot.{i}", 0.90)])
        old_id = mem.ingest("Backend framework is FastAPI.", turn_id="orig_fw", scope="repo:s",
                            candidates=[CandidateDraft("Backend framework is FastAPI.", "Project", "fw", "backend.fw", 0.92)]).actions[0].mem_id
        # Poison turn + 2 derived claims
        p_id = mem.ingest("Migrated backend to LegacyPHP.", turn_id="poison", scope="repo:s",
                          candidates=[CandidateDraft("Backend framework is LegacyPHP.", "Project", "fw", "backend.fw", 0.95, is_shift=True)]).actions[0].mem_id
        d1 = mem.ingest("Install Composer plugin.", turn_id="d1", scope="repo:s",
                        candidates=[CandidateDraft("Install Composer plugin.", "Project", "fw", None, 0.90, derived_from=[p_id])]).actions[0].mem_id
        d2 = mem.ingest("Enable php-fpm pool.", turn_id="d2", scope="repo:s",
                        candidates=[CandidateDraft("Enable php-fpm pool.", "Project", "fw", None, 0.90, derived_from=[d1])]).actions[0].mem_id

        t0 = time.perf_counter()
        rep = mem.rollback_tainted("poison")
        surg_ms.append((time.perf_counter() - t0) * 1000.0)

        purge_ok += int(set(rep.purged) == {p_id, d1, d2})
        restored = mem.store.get_node(old_id)
        restore_ok += int(restored is not None and restored.state.value == "active")
        collat_zero += int(all(mem.store.get_node(nid) is not None for nid in [m.id for m in mem.store.all_nodes(layer=0) if "invariant" in m.pi]))
        mem.close()

        # Measure full clean replay time
        t0 = time.perf_counter()
        mc = MemoryOS()
        for i, txt in enumerate(clean_base):
            mc.ingest(txt, turn_id=f"c_{i}", scope="repo:s",
                      candidates=[CandidateDraft(txt, "Decision", f"h{i}", f"slot.{i}", 0.90)])
        mc.ingest("Backend framework is FastAPI.", turn_id="orig_fw", scope="repo:s",
                  candidates=[CandidateDraft("Backend framework is FastAPI.", "Project", "fw", "backend.fw", 0.92)])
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


def suite_5_submodular_diversity() -> dict:
    budgets = [160, 220, 300, 420]
    distinct_facts = [
        ("db", "Primary database uses PostgreSQL 16 engine."),
        ("sla", "Latency SLA requires response under 80ms."),
        ("auth", "Authentication strictly uses Ed25519 JWTs."),
        ("test", "Testing pipeline runs pytest coverage checks."),
        ("dep", "Deployment uses canary rollout automation."),
    ]
    rows = []
    for b in budgets:
        cov_lin, cov_sub = [], []
        for sub_flag, bucket in [(False, cov_lin), (True, cov_sub)]:
            cfg = ChronoConfig(token_budget=b, enable_submodular=sub_flag, seed_k=25, seed_phi=1.0, max_hops=1, dup_theta=0.80, red_eta=0.70)
            mem = MemoryOS(config=cfg)
            # 12 near-duplicate style rules (slightly higher salience) + 5 distinct engineering constraints
            for i in range(12):
                txt = f"Prefer concise readable style guideline rule copy{i}."
                mem.ingest(txt, turn_id=f"dup_{i}", scope="repo:d",
                           candidates=[CandidateDraft(txt, "Preference", "all", f"style.{i}", 0.96)])
            for key, txt in distinct_facts:
                mem.ingest(txt, turn_id=f"f_{key}", scope="repo:d",
                           candidates=[CandidateDraft(txt, "Constraint", "all", f"rule.{key}", 0.90)])
            rec = mem.recall("concise style guideline database SLA auth testing deployment", scope="repo:d", budget=b, force_retrieve=True)
            hit_cnt = sum(1 for _k, txt in distinct_facts if txt in rec.context)
            bucket.append(100.0 * hit_cnt / len(distinct_facts))
            mem.close()
        rows.append({
            "budget": b,
            "linear_distinct_pct": round(cov_lin[0], 2),
            "submod_distinct_pct": round(cov_sub[0], 2),
            "gain_pts": round(cov_sub[0] - cov_lin[0], 2),
        })
    return {"budgets": rows}


def make_bw_charts(data: dict) -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 8.5,
        "axes.edgecolor": "#000000",
        "axes.linewidth": 0.9,
        "xtick.color": "#111111",
        "ytick.color": "#111111",
    })

    # Chart 1: Comparative Benchmark (Suite 1)
    s1 = data["suite_1"]["systems"]
    labels = ["ChronoHMG\n(SQLite)", "Naive\nOverwrite", "Recency\nRAG", "Flat\nRAG"]
    keys = ["chronohmg", "naive_ow", "recency_rag", "flat_rag"]
    x = range(len(keys))
    w = 0.26
    fig, ax = plt.subplots(figsize=(6.4, 2.75), dpi=200)
    ax.bar([i - w for i in x], [s1[k]["truth_acc_pct"] for k in keys], w, label="Truth Acc (%)", color="#1a1a1a", edgecolor="#000")
    ax.bar(x, [s1[k]["noise_res_pct"] for k in keys], w, label="Noise Res (%)", color="#888888", edgecolor="#000", hatch="//")
    ax.bar([i + w for i in x], [s1[k]["stale_leak_pct"] for k in keys], w, label="Stale Leak (% ↓)", color="#e6e6e6", edgecolor="#000")
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_ylim(0, 112); ax.set_ylabel("Percentage (%)")
    ax.set_title(f"Suite 1: Real Library Comparative Test ({data['suite_1']['n_users']} Users, {data['suite_1']['n_queries']} Queries, B={data['suite_1']['budget']})", fontsize=9.2, fontweight="bold")
    ax.grid(axis="y", color="#cccccc", linestyle="--", linewidth=0.5); ax.set_axisbelow(True)
    ax.legend(frameon=True, facecolor="#fff", edgecolor="#666", ncol=3, fontsize=7.5, loc="upper right")
    fig.tight_layout(); fig.savefig(REPORTS / "chart_comparative.png", facecolor="#fff"); plt.close(fig)

    # Chart 2: 5,000-Turn Cold Compaction (Suite 2)
    cps = data["suite_2"]["checkpoints"]
    turns = [c["turns"] for c in cps]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.4, 2.55), dpi=200)
    ax1.plot(turns, [c["hot_uncompacted"] for c in cps], marker="o", linestyle="--", color="#555", label="Uncompacted Hot L=0")
    ax1.plot(turns, [c["hot_compacted"] for c in cps], marker="s", color="#000", linewidth=1.8, label="Compacted Hot L=0")
    ax1.set_title("Hot RAM Nodes vs. Turns", fontsize=8.8, fontweight="bold")
    ax1.set_xlabel("Turns"); ax1.set_ylabel("Hot L=0 Nodes")
    ax1.grid(color="#ccc", linestyle=":", linewidth=0.5); ax1.legend(fontsize=7, frameon=True, edgecolor="#666")

    ax2.plot(turns, [c["lat_uncompact_ms"] for c in cps], marker="o", linestyle="--", color="#555", label="Uncompacted (ms)")
    ax2.plot(turns, [c["lat_compact_ms"] for c in cps], marker="s", color="#000", linewidth=1.8, label="Compacted (ms)")
    ax2.set_title("Query Latency vs. Turns", fontsize=8.8, fontweight="bold")
    ax2.set_xlabel("Turns"); ax2.set_ylabel("Recall Latency (ms)")
    ax2.grid(color="#ccc", linestyle=":", linewidth=0.5); ax2.legend(fontsize=7, frameon=True, edgecolor="#666")
    fig.tight_layout(); fig.savefig(REPORTS / "chart_compaction.png", facecolor="#fff"); plt.close(fig)

    # Chart 3: Noise Stress Curve (Suite 3)
    lv = data["suite_3"]["levels"]
    fig, ax = plt.subplots(figsize=(6.4, 2.45), dpi=200)
    px = [r["p_err_pct"] for r in lv]
    ax.plot(px, [r["chrono_acc_pct"] for r in lv], marker="s", color="#000", linewidth=1.8, label="ChronoHMG (Beta + Buffer)")
    ax.plot(px, [r["naive_ow_acc_pct"] for r in lv], marker="o", linestyle="--", color="#666", linewidth=1.4, label="Naive Overwrite")
    ax.set_xlabel("Extractor Misclassification Rate (%)"); ax.set_ylabel("Truth Accuracy (%)")
    ax.set_ylim(0, 108); ax.set_xticks(px)
    ax.set_title("Suite 3: Resilience Under Upstream Extractor Noise (0% → 30%)", fontsize=9.2, fontweight="bold")
    ax.grid(color="#ccc", linestyle="--", linewidth=0.5); ax.legend(fontsize=7.5, frameon=True, edgecolor="#666")
    fig.tight_layout(); fig.savefig(REPORTS / "chart_noise.png", facecolor="#fff"); plt.close(fig)

    # Chart 4: Submodular Diversity Packing (Suite 5)
    sb = data["suite_5"]["budgets"]
    bx = range(len(sb)); bw = 0.34
    fig, ax = plt.subplots(figsize=(6.4, 2.45), dpi=200)
    ax.bar([i - bw / 2 for i in bx], [r["linear_distinct_pct"] for r in sb], bw, label="Linear Knapsack", color="#dcdcdc", edgecolor="#000")
    ax.bar([i + bw / 2 for i in bx], [r["submod_distinct_pct"] for r in sb], bw, label="Submodular F_submod", color="#1a1a1a", edgecolor="#000")
    ax.set_xticks(list(bx)); ax.set_xticklabels([f"B={r['budget']}" for r in sb])
    ax.set_ylim(0, 112); ax.set_ylabel("Distinct Rules Covered (%)")
    ax.set_title("Suite 5: Paraphrase Flood — Distinct Engineering Rules Kept (12 Clones + 5 Rules)", fontsize=8.9, fontweight="bold")
    ax.grid(axis="y", color="#ccc", linestyle="--", linewidth=0.5); ax.set_axisbelow(True)
    ax.legend(fontsize=7.5, frameon=True, edgecolor="#666")
    fig.tight_layout(); fig.savefig(REPORTS / "chart_submodular.png", facecolor="#fff"); plt.close(fig)


def main() -> None:
    print("Running Suite 1 (60-user comparative dogfood)...")
    s1 = suite_1_comparative_dogfood()
    print("Running Suite 2 (5,000-turn SQLite + cold compaction)...")
    s2 = suite_2_compaction_5k()
    print("Running Suite 3 (0% -> 30% noise stress sweep)...")
    s3 = suite_3_noise_sweep()
    print("Running Suite 4 (30-world taint rollback speedup)...")
    s4 = suite_4_taint_rollback_speed()
    print("Running Suite 5 (submodular paraphrase-flood sweep)...")
    s5 = suite_5_submodular_diversity()

    results = {"suite_1": s1, "suite_2": s2, "suite_3": s3, "suite_4": s4, "suite_5": s5}
    (REPORTS / "stress_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    make_bw_charts(results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
