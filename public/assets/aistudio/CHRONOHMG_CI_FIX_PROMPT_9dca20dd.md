# ChronoHMG: fix the failing CI jobs

## Who you are and how to work
You are applying a patch that has already been tested. You cannot run code here, so precision matters more than initiative.

1. Apply **only** the edits below, exactly as written. Lines starting with `-` are removed, lines starting with `+` are added, and the others are unchanged context.
2. Find each spot by its context lines. Line numbers in `@@` headers are only hints.
3. Do not rewrite whole files, rename anything, reformat, "improve" nearby code or add files that are not listed.
4. Keep Python indentation exactly. Do not remove existing `# type: ignore` comments unless an edit does so.
5. If the context for an edit does not match the file, **stop and report that edit**. Do not guess.
6. Do not claim that tests, lint or type checks pass. You cannot run them.
7. Work through one file at a time, then list the files you changed and any edit you skipped.


## Part 1: Edits to existing files

### `benchmarks/ablation.py`

```diff
@@ -15,6 +15,7 @@
 import argparse
 import importlib.util
 import json
+import sys
 import time
 from collections.abc import Callable
 from contextlib import contextmanager
@@ -22,6 +23,8 @@
 from pathlib import Path
 from typing import Any
 
+sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
+
 import chronohmg.mos as _mos_mod
 from chronoarena.adapters import ChronoHMGAdapter
 from chronoarena.attacks import generate_attack_scenarios
```

### `benchmarks/stress_suite.py`

```diff
@@ -236,9 +236,9 @@
                     sc_st["scope_tot"] += 1
 
             for bname, fn in [
-                ("flat_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget: flat.query(_q, _s, _t, _b)),
-                ("recency_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget: rec.query(_q, _s, _t, _b)),
-                ("naive_ow", lambda _q=qtxt, _s=qscope, _b=budget: now.query(_q, _s, _b)),
+                ("flat_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget, _f=flat: _f.query(_q, _s, _t, _b)),
+                ("recency_rag", lambda _q=qtxt, _s=qscope, _t=t, _b=budget, _r=rec: _r.query(_q, _s, _t, _b)),
+                ("naive_ow", lambda _q=qtxt, _s=qscope, _b=budget, _n=now: _n.query(_q, _s, _b)),
             ]:
                 t0 = time.perf_counter()
                 btxt, btok = fn()
```

### `src/chronohmg/async_client.py`

```diff
@@ -6,7 +6,16 @@
 from typing import Any
 
 from .client import ChronoMemory, MemoryHit
-from .models import BlameInfo, CompactReport, IngestAction, IngestResult, LifecycleState, MemoryNode, RecallResult, RollbackReport
+from .models import (
+    BlameInfo,
+    CompactReport,
+    IngestAction,
+    IngestResult,
+    LifecycleState,
+    MemoryNode,
+    RecallResult,
+    RollbackReport,
+)
 
 
 class AsyncChronoMemory:
```

### `src/chronohmg/config.py`

```diff
@@ -109,7 +109,7 @@
             raise ValueError("replace_eps must be in (0, 0.1)")
 
     @classmethod
-    def from_file(cls, path: str | Path) -> "ChronoConfig":
+    def from_file(cls, path: str | Path) -> ChronoConfig:
         """Load and validate configuration from a JSON or TOML file (defaults if missing)."""
         p = Path(path)
         if not p.exists():
@@ -138,7 +138,7 @@
         cfg.validate()
         return cfg
 
-    def with_env_overrides(self, prefix: str = "CHRONOHMG_") -> "ChronoConfig":
+    def with_env_overrides(self, prefix: str = "CHRONOHMG_") -> ChronoConfig:
         """Return a validated copy with matching ``{prefix}{FIELD}`` environment overrides applied."""
         data = {f.name: getattr(self, f.name) for f in fields(self)}
         for f in fields(self):
```

### `src/chronohmg/constraints.py`

```diff
@@ -3,12 +3,15 @@
 from __future__ import annotations
 
 import math
+import os
 import re
+import time
 from dataclasses import dataclass
 from typing import Any, Protocol
 
 from .models import ChronoHMGError
 from .protocols import Embedder
+from .redact import scan_and_redact
 
 _CONSTRAINT_VERBS = (
     r"(?:touch|edit|modify|change|break|delete|remove|push|force[- ]?push|commit|alter|"
@@ -197,3 +200,32 @@
         reason="regex_rule_match" if matched else "no_rule_match",
     )
 
+
+
+class _BudgetedClient:
+    """Cap LLM calls and total time so hooks stay fast; redact before sending."""
+
+    def __init__(self, inner: JSONChatClient, max_calls: int = 15, max_seconds: float = 8.0) -> None:
+        self._inner = inner
+        self._calls_left = max_calls
+        self._deadline = time.monotonic() + max_seconds
+
+    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
+        """Classify one redacted sentence within the call budget."""
+        if self._calls_left <= 0 or time.monotonic() > self._deadline:
+            raise ChronoHMGError("semantic constraint budget used up")
+        self._calls_left -= 1
+        try:
+            return self._inner.chat_json(system, scan_and_redact(user).sanitized, temperature=temperature)
+        except ChronoHMGError:
+            self._calls_left = 0
+            raise
+
+
+def semantic_client_from_env() -> JSONChatClient | None:
+    """Return an LLM client only when ``CHRONOHMG_SEMANTIC_CONSTRAINTS=llm`` is set."""
+    if os.environ.get("CHRONOHMG_SEMANTIC_CONSTRAINTS", "").lower() != "llm":
+        return None
+    from .adapters.openai_compat import OpenAICompatClient
+
+    return _BudgetedClient(OpenAICompatClient(timeout=3.0, max_retries=0))
```

### `src/chronohmg/daemon/config.py`

```diff
@@ -82,7 +82,7 @@
         return f"http://{host}:{self.port}"
 
     @classmethod
-    def from_file(cls, path: str | Path, *, validate: bool = True) -> "DaemonConfig":
+    def from_file(cls, path: str | Path, *, validate: bool = True) -> DaemonConfig:
         """Load daemon settings from a JSON file (defaults if missing), validating by default."""
         p = Path(path).expanduser()
         if not p.exists():
@@ -99,7 +99,7 @@
             cfg.validate()
         return cfg
 
-    def with_env_overrides(self, prefix: str = "CHRONOHMGD_", *, validate: bool = True) -> "DaemonConfig":
+    def with_env_overrides(self, prefix: str = "CHRONOHMGD_", *, validate: bool = True) -> DaemonConfig:
         """Return a copy with ``{prefix}{FIELD}`` environment overrides applied."""
         data: dict[str, Any] = {f.name: getattr(self, f.name) for f in fields(self)}
         for f in fields(self):
```

### `src/chronohmg/daemon/harvester.py`

```diff
@@ -18,7 +18,13 @@
 from pathlib import Path
 from typing import Any
 
-from ..constraints import CONSTRAINT_RE, JSONChatClient, detect_constraint_semantic, is_constraint_sentence
+from ..constraints import (
+    CONSTRAINT_RE,
+    JSONChatClient,
+    detect_constraint_semantic,
+    is_constraint_sentence,
+    semantic_client_from_env,
+)
 from ..encoding import normalize_scope
 from ..models import LifecycleState
 from ..mos import MemoryOS
@@ -220,7 +226,8 @@
             st = sent.strip()
             if not st or len(st) < 6:
                 continue
-            if semantic_embedder is not None or (semantic_llm_client is not None and allow_remote_semantic):
+            is_c = is_constraint_sentence(st)
+            if not is_c and (semantic_embedder is not None or (semantic_llm_client is not None and allow_remote_semantic)):
                 det = detect_constraint_semantic(
                     st,
                     embedder=semantic_embedder,
@@ -230,8 +237,6 @@
                     use_rule_fallback=True,
                 )
                 is_c = det.is_constraint
-            else:
-                is_c = is_constraint_sentence(st)
             if is_c:
                 _append_unique(constraints, st, limit=6)
             if _DECISION_RE.search(st):
@@ -567,6 +572,10 @@
 
     goal_box: dict[str, str] = {"goal": ""}
     latest_requests: list[str] = []
+    # Runs only on the one session already selected for this repo.
+    if semantic_llm_client is None:
+        semantic_llm_client = semantic_client_from_env()
+        allow_remote_semantic = semantic_llm_client is not None
     constraints: list[str] = []
     decisions: list[str] = []
     files_edited: list[str] = list(git_snap["files_edited"])
@@ -832,9 +841,9 @@
             )
     for oc_db in oc_paths:
         if oc_db.is_file():
-            parsed, status = parse_opencode_db(oc_db, repo_dir=root)
-            if status == "ok" and parsed is not None:
-                candidates.append((parsed["ts"], "opencode", parsed, str(oc_db)))
+            oc_parsed, status = parse_opencode_db(oc_db, repo_dir=root)
+            if status == "ok" and oc_parsed is not None:
+                candidates.append((oc_parsed["ts"], "opencode", oc_parsed, str(oc_db)))
 
     if not candidates:
         return None
```

### `src/chronohmg/daemon/http_server.py`

```diff
@@ -232,7 +232,8 @@
     @property
     def runtime(self) -> DaemonRuntime:
         """Return the shared :class:`DaemonRuntime` attached to the HTTP server."""
-        return self.server.runtime  # type: ignore[attr-defined]
+        runtime: DaemonRuntime = self.server.runtime  # type: ignore[attr-defined]
+        return runtime
 
     def _resolve_agent_id(
         self,
@@ -293,7 +294,7 @@
         self.end_headers()
 
         def _emit(event_name: str, data: dict[str, Any]) -> bool:
-            chunk = f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
+            chunk = f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
             try:
                 self.wfile.write(chunk)
                 self.wfile.flush()
@@ -1205,13 +1206,13 @@
                 raw_scope = str(body.get("scope", self.runtime.cfg.default_scope))
                 scope = sanitize_scope(raw_scope)
                 nodes = mem.list_nodes(scope=scope, state="active", limit=100_000)
-                removed = 0
+                removed_count = 0
                 for n in nodes:
                     if n.scope == scope and mem.delete(n.id, agent_id=agent_id, reason="delete_all"):
-                        removed += 1
-                self.runtime.tracker.record(agent_id=agent_id, op="delete", scope=scope, summary=f"delete_all count={removed}", ok=True)
+                        removed_count += 1
+                self.runtime.tracker.record(agent_id=agent_id, op="delete", scope=scope, summary=f"delete_all count={removed_count}", ok=True)
                 mem.persist_stats()
-                self._send_json(HTTPStatus.OK, {"ok": True, "scope": scope, "deleted": removed})
+                self._send_json(HTTPStatus.OK, {"ok": True, "scope": scope, "deleted": removed_count})
                 return
 
             if path == "/v1/explain":
```

### `src/chronohmg/daemon/mcp_server.py`

```diff
@@ -742,7 +742,7 @@
         if method == "resources/read":
             uri = str(params.get("uri", ""))
             try:
-                data, err = self._read_resource(uri)
+                res_data, err = self._read_resource(uri)
             except ChronoHMGError as exc:
                 return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
             if err is not None:
@@ -752,7 +752,7 @@
                 "id": req_id,
                 "result": {
                     "contents": [
-                        {"uri": uri, "mimeType": "application/json", "text": json.dumps(data, indent=2)}
+                        {"uri": uri, "mimeType": "application/json", "text": json.dumps(res_data, indent=2)}
                     ]
                 },
             }
```

### `src/chronohmg/defaults.py`

```diff
@@ -6,7 +6,7 @@
 import math
 import re
 
-from .constraints import CONSTRAINT_RE, JSONChatClient, detect_constraint_semantic
+from .constraints import CONSTRAINT_RE, JSONChatClient, detect_constraint_semantic, semantic_client_from_env
 from .encoding import l2_normalize
 from .models import CandidateDraft
 from .protocols import Embedder
@@ -231,12 +231,17 @@
                 )
 
         # Optional semantic constraint check (never invokes remote LLM unless allow_remote_semantic=True)
-        if self.semantic_embedder is not None or (self.semantic_llm_client is not None and self.allow_remote_semantic):
+        llm_client, allow_remote = self.semantic_llm_client, self.allow_remote_semantic
+        if llm_client is None:
+            # Fresh per sentence, so a long-running daemon never exhausts the budget.
+            llm_client = semantic_client_from_env()
+            allow_remote = llm_client is not None
+        if self.semantic_embedder is not None or (llm_client is not None and allow_remote):
             det = detect_constraint_semantic(
                 s,
                 embedder=self.semantic_embedder,
-                llm_client=self.semantic_llm_client,
-                allow_remote=self.allow_remote_semantic,
+                llm_client=llm_client,
+                allow_remote=allow_remote,
                 threshold=self.semantic_threshold,
                 use_rule_fallback=False,
             )
```

### `src/chronohmg/demo_ui.py`

```diff
@@ -13,6 +13,7 @@
 import re
 import sys
 import time
+from collections.abc import Callable
 from typing import Any, TextIO
 
 from . import __version__
@@ -161,7 +162,7 @@
     width: int,
     use_unicode: bool,
     pal: _Palette,
-    color_fn: Any,
+    color_fn: Callable[[str], str],
 ) -> str:
     clamped = max(0.0, min(1.0, ratio))
     filled = int(round(clamped * width))
```

### `src/chronohmg/encoding.py`

```diff
@@ -82,13 +82,13 @@
 
 def make_memory_id(norm_pi: str, scope: str, tau_obs: float) -> str:
     """Generate deterministic ``mem_<sha256[:12]>`` ID from proposition, scope, and clock."""
-    payload = f"{norm_pi.lower()}|{scope.lower()}|{tau_obs:.4f}".encode("utf-8")
+    payload = f"{norm_pi.lower()}|{scope.lower()}|{tau_obs:.4f}".encode()
     return "mem_" + hashlib.sha256(payload).hexdigest()[:12]
 
 
 def make_hub_id(scope: str, concept_slug: str) -> str:
     """Generate deterministic ``hub_<sha256[:10]>`` ID for an L=1 concept hub."""
-    raw = f"hub|{scope.lower()}|{concept_slug.lower()}".encode("utf-8")
+    raw = f"hub|{scope.lower()}|{concept_slug.lower()}".encode()
     return "hub_" + hashlib.sha256(raw).hexdigest()[:10]
 
 
```

### `src/chronohmg/mos.py`

```diff
@@ -172,7 +172,7 @@
         """Close the underlying SQLite store and checkpoint WAL if on disk."""
         self.store.close()
 
-    def __enter__(self) -> "MemoryOS":
+    def __enter__(self) -> MemoryOS:
         return self
 
     def __exit__(self, *_exc: object) -> None:
@@ -463,9 +463,9 @@
                 hot_hits.append((sim, mid))
         hot_hits.sort(key=lambda x: x[0], reverse=True)
         for sim, mid in hot_hits[:8]:
-            existing = self.store.get_node(mid)
-            if existing is not None and existing.state != LifecycleState.ARCHIVED:
-                competitors.append((existing, sim))
+            node = self.store.get_node(mid)
+            if node is not None and node.state != LifecycleState.ARCHIVED:
+                competitors.append((node, sim))
                 seen_ids.add(mid)
         competitors.sort(key=lambda x: x[1], reverse=True)
 
```

### `tests/test_api_quality.py`

```diff
@@ -5,7 +5,6 @@
 import ast
 import io
 import json
-import tomllib
 import urllib.error
 import xml.etree.ElementTree as ET
 from pathlib import Path
@@ -25,6 +24,7 @@
 
 def test_py_typed_marker_and_version_sync():
     assert (SRC_PKG / "py.typed").exists()
+    tomllib = pytest.importorskip("tomllib")  # stdlib from Python 3.11
     pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
     assert chronohmg.__version__ == pyproject["project"]["version"]
 
@@ -139,7 +139,7 @@
 
 
 class _FakeHTTPResp(io.BytesIO):
-    def __enter__(self) -> "_FakeHTTPResp":
+    def __enter__(self) -> _FakeHTTPResp:
         return self
 
     def __exit__(self, *_exc: object) -> None:
```

### `tests/test_connected_brain.py`

```diff
@@ -28,7 +28,8 @@
 from chronohmg import MemoryOS
 from chronohmg.config import ChronoConfig
 from chronohmg.daemon import DaemonConfig, MCPServer, create_http_server
-from chronohmg.daemon.cli import build_ide_configs, main as daemon_main
+from chronohmg.daemon.cli import build_ide_configs
+from chronohmg.daemon.cli import main as daemon_main
 from chronohmg.daemon.clients import (
     CODEX_BLOCK_END,
     CODEX_BLOCK_START,
```

### `tests/test_daemon.py`

```diff
@@ -14,7 +14,8 @@
 
 from chronohmg import MemoryOS
 from chronohmg.daemon import DaemonConfig, MCPServer, create_http_server, render_dashboard
-from chronohmg.daemon.cli import build_ide_configs, main as daemon_main
+from chronohmg.daemon.cli import build_ide_configs
+from chronohmg.daemon.cli import main as daemon_main
 
 
 def _http_req(url: str, *, method: str = "GET", body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
```

### `tests/test_phase1_security.py`

```diff
@@ -7,8 +7,6 @@
 import threading
 from pathlib import Path
 
-import pytest
-
 from chronohmg import MemoryOS
 from chronohmg.daemon.config import DaemonConfig
 from chronohmg.daemon.http_server import create_http_server
```

### `tests/test_phase2_handoff.py`

```diff
@@ -9,8 +9,6 @@
 import time
 from pathlib import Path
 
-import pytest
-
 from chronohmg import MemoryOS
 from chronohmg.daemon.clients import connect_clients
 
```

### `tests/test_v060.py`

```diff
@@ -16,6 +16,7 @@
 from chronohmg import (
     AsyncChronoMemory,
     ChronoMemory,
+    CompactReport,
     IngestAction,
     IngestResult,
     LangChainMemoryAdapter,
@@ -24,7 +25,6 @@
     MemoryNode,
     RecallResult,
     RollbackReport,
-    CompactReport,
     SecretDetectedError,
     make_async_fastapi_dependency,
     make_fastapi_dependency,
```

## Part 2: New test file

Create `tests/test_semantic_switch.py` with exactly this content:

```python
"""The semantic constraint switch is opt-in, redacts, and reaches ingest."""

from chronohmg import constraints
from chronohmg.defaults import RuleExtractor


class _FakeClient:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def chat_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, object]:
        self.seen.append(user)
        return {"is_constraint": True, "confidence": 0.9}


def test_switch_is_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("CHRONOHMG_SEMANTIC_CONSTRAINTS", raising=False)
    assert constraints.semantic_client_from_env() is None


def test_budget_redacts_before_sending() -> None:
    fake = _FakeClient()
    constraints._BudgetedClient(fake).chat_json("s", "My password is Abc123!x")
    assert "Abc123" not in fake.seen[0]


def test_env_switch_reaches_ingest(monkeypatch) -> None:
    fake = _FakeClient()
    monkeypatch.setattr("chronohmg.defaults.semantic_client_from_env", lambda: fake)
    RuleExtractor()._extract_one("Please refrain from upgrading React.", "repo:x")
    assert fake.seen
```

## Part 3: README
Add this short section, without changing anything else:

```markdown
### Optional: semantic constraint detection
Off by default. Set `CHRONOHMG_SEMANTIC_CONSTRAINTS=llm` to have sentences the built-in rules miss
classified by an OpenAI-compatible model (`LLM_BASE_URL`, default local Ollama; `LLM_MODEL`; `LLM_API_KEY`).
Text is secret-redacted first. If `LLM_BASE_URL` points to a remote service, that text leaves your machine.
```

Set the variable in the environment that launches your agents, so hooks and the MCP server inherit it.
