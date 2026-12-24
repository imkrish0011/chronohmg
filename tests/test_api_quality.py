"""Quality contract tests enforcing v0.2.0 professional library standards."""

from __future__ import annotations

import ast
import io
import json
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import pytest

import chronohmg
from chronohmg import CandidateDraft, ChronoHMGError, Edge, EdgeType, MemoryOS
from chronohmg.adapters import OpenAICompatClient, OpenAICompatEmbedder
from chronohmg.cli import main as cli_main
from chronohmg.models import LifecycleState, MemoryNode, SourceTier

ROOT = Path(__file__).resolve().parent.parent
SRC_PKG = ROOT / "src" / "chronohmg"


def test_py_typed_marker_and_version_sync():
    assert (SRC_PKG / "py.typed").exists()
    tomllib = pytest.importorskip("tomllib")  # stdlib from Python 3.11
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert chronohmg.__version__ == pyproject["project"]["version"]


def test_hundred_percent_public_docstrings():
    missing: list[str] = []
    for path in sorted(SRC_PKG.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(SRC_PKG)
        if not ast.get_docstring(tree):
            missing.append(f"{rel}:<module>")
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if not node.name.startswith("_") and not ast.get_docstring(node):
                    missing.append(f"{rel}:{node.name}@{node.lineno}")
    assert missing == [], f"Missing docstrings: {missing}"


def test_batch_store_queries_exceed_sqlite_999_limit():
    with MemoryOS() as mem:
        ids: list[str] = []
        for i in range(950):
            mid = f"mem_batch_{i:04d}"
            ids.append(mid)
            mem.store.upsert_node(
                MemoryNode(
                    id=mid,
                    pi=f"Batch fact {i}",
                    tau_obs=float(i),
                    obs_iso="2026-01-01T00:00:00Z",
                    tau_start=float(i),
                    tau_end=None,
                    tau_upd=float(i),
                    category="Project",
                    layer=0,
                    scope="repo:batch",
                    slot_key=None,
                    state=LifecycleState.ACTIVE,
                    source_tier=SourceTier.EXPLICIT,
                    alpha=9.0,
                    beta=1.0,
                    confidence=0.9,
                    importance=0.9,
                    freq_count=1,
                    salience=0.9,
                    token_cost=4,
                    t_create=f"t{i}",
                    agent_id="local",
                    embedding=(1.0,) + (0.0,) * (mem.embedder.dim - 1),
                )
            )
            if i > 0:
                mem.store.upsert_edge(Edge(ids[i - 1], mid, EdgeType.SIMILAR_TO, 0.7, float(i)))

        got = mem.store.get_nodes_batch(ids + ["mem_missing"])
        assert len(got) == 950
        assert "mem_missing" not in got
        assert got[ids[0]].pi == "Batch fact 0"
        assert got[ids[-1]].pi == "Batch fact 949"

        inc = mem.store.incident_edges_batch(ids, edge_types={EdgeType.SIMILAR_TO.value})
        assert len(inc[ids[0]]) == 1
        assert len(inc[ids[1]]) == 2
        assert len(inc[ids[-1]]) == 1


def test_xml_format_escapes_special_characters():
    with MemoryOS() as mem:
        mem.ingest(
            'Rule: keep latency < 50ms & retries <= 3 for "prod" APIs.',
            turn_id="t1",
            scope="repo:xml",
            candidates=[CandidateDraft('Rule: keep latency < 50ms & retries <= 3 for "prod" APIs.', category="Constraint", salience=0.95)],
        )
        res = mem.recall("latency retries", scope="repo:xml", fmt="xml", force_retrieve=True)
        assert res.context
        parsed = ET.fromstring(res.context)
        assert parsed.tag == "chronohmg_context"
        assert "latency < 50ms & retries <= 3" in parsed.findtext("fact")


def test_cli_version_and_repr_helpers(capsys):
    with pytest.raises(SystemExit) as exc:
        cli_main(["--version"])
    assert exc.value.code == 0
    assert chronohmg.__version__ in capsys.readouterr().out

    with MemoryOS() as mem:
        assert "MemoryOS(" in repr(mem)
        assert "HMGStore(" in repr(mem.store)


def test_recall_orders_results_by_utility_not_shortest_token_cost():
    with MemoryOS(budget=640) as mem:
        mem.ingest(
            "Detailed architecture rule: format API error responses strictly as RFC 7807 Problem Details JSON with type, title, status, detail fields.",
            turn_id="t1", scope="repo:api",
            candidates=[CandidateDraft(
                "Detailed architecture rule: format API error responses strictly as RFC 7807 Problem Details JSON with type, title, status, detail fields.",
                category="Constraint", slot_key="api.errors", salience=0.95,
            )],
        )
        mem.ingest(
            "API errors use RFC 7807.",
            turn_id="t2", scope="repo:api",
            candidates=[CandidateDraft("API errors use RFC 7807.", category="Preference", salience=0.80)],
        )
        res = mem.recall("How should API error responses be formatted as RFC 7807 Problem Details?", scope="repo:api", force_retrieve=True)
        assert res.memory_ids
        top_node = mem.store.get_node(res.memory_ids[0])
        assert top_node is not None and "Problem Details" in top_node.pi


class _FakeHTTPResp(io.BytesIO):
    def __enter__(self) -> _FakeHTTPResp:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def test_openai_compat_strips_fences_retries_429_and_checks_dim():
    client = OpenAICompatClient(base_url="http://127.0.0.1:9/v1", max_retries=2, backoff_seconds=0.0)
    calls = {"n": 0}

    def fake_urlopen(_req, timeout=30.0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError("http://127.0.0.1:9/v1", 429, "rate limit", None, None)
        body = {
            "choices": [
                {"message": {"content": '```json\n{"facts":[{"pi":"Likes Rust"}]}\n```'}}
            ]
        }
        return _FakeHTTPResp(json.dumps(body).encode("utf-8"))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        out = client.chat_json("sys", "user")
    assert calls["n"] == 2
    assert out == {"facts": [{"pi": "Likes Rust"}]}

    # Embedding dimension validation
    emb = OpenAICompatEmbedder(client, embed_model="m", dim=4)
    with patch("urllib.request.urlopen", return_value=_FakeHTTPResp(json.dumps({"data": [{"embedding": [0.1, 0.2]}]}).encode("utf-8"))):
        with pytest.raises(ChronoHMGError, match="Expected embedding dim 4"):
            emb.embed_doc("hello")
