"""Thread-safe zero-dependency localhost HTTP JSON server for ``chronohmgd``."""

from __future__ import annotations

from dataclasses import asdict
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
import threading
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .. import __version__
from ..config import ChronoConfig
from ..models import ChronoHMGError, SecretDetectedError
from ..mos import MemoryOS
from .config import DaemonConfig

logger = logging.getLogger("chronohmg.daemon")


class DaemonRuntime:
    """Owns the shared :class:`MemoryOS` kernel, uptime tracking, and optional compaction loop."""

    def __init__(self, daemon_cfg: DaemonConfig, mem: MemoryOS | None = None) -> None:
        daemon_cfg.validate()
        self.cfg = daemon_cfg
        self.started_at = time.monotonic()
        self._owns_mem = mem is None
        if mem is not None:
            self.mem = mem
        else:
            chrono_cfg = ChronoConfig(
                token_budget=daemon_cfg.budget,
                strict_scope=daemon_cfg.strict_scope,
                rate_limit_writes_per_min=daemon_cfg.rate_limit_writes_per_min,
            )
            self.mem = MemoryOS(
                db_path=daemon_cfg.db_path,
                cold_log=daemon_cfg.resolved_cold_log(),
                config=chrono_cfg,
            )
        self._req_lock = threading.Lock()
        self._http_requests = 0
        self._http_errors = 0
        self._stop_event = threading.Event()
        self._compact_thread: threading.Thread | None = None

    def start_background_tasks(self) -> None:
        """Start the optional periodic compaction sweep when ``compact_interval_sec > 0``."""
        if self.cfg.compact_interval_sec <= 0.0 or self._compact_thread is not None:
            return

        def _loop() -> None:
            while not self._stop_event.wait(self.cfg.compact_interval_sec):
                try:
                    rep = self.mem.compact()
                    if rep.evicted:
                        logger.info("background compact evicted=%d cold=%d", rep.evicted, rep.cold_total)
                except Exception:  # pragma: no cover - defensive daemon guard
                    logger.exception("background compact sweep failed")

        self._compact_thread = threading.Thread(target=_loop, name="chronohmgd-compact", daemon=True)
        self._compact_thread.start()

    def record_request(self, *, is_error: bool = False) -> None:
        """Increment HTTP request and error counters safely across handler threads."""
        with self._req_lock:
            self._http_requests += 1
            if is_error:
                self._http_errors += 1

    def uptime_seconds(self) -> float:
        """Return daemon uptime in seconds."""
        return max(0.0, time.monotonic() - self.started_at)

    def stats_payload(self) -> dict[str, Any]:
        """Build the full JSON snapshot consumed by ``/v1/stats`` and ``chronohmgd top``."""
        with self._req_lock:
            reqs = self._http_requests
            errs = self._http_errors
        base = self.mem.stats()
        base["daemon"] = {
            "version": __version__,
            "host": self.cfg.host,
            "port": self.cfg.port,
            "db_path": self.mem.store.db_path,
            "uptime_sec": round(self.uptime_seconds(), 2),
            "http_requests": reqs,
            "http_errors": errs,
            "auth_enabled": bool(self.cfg.auth_token),
            "rate_limit_writes_per_min": self.cfg.rate_limit_writes_per_min,
            "token_budget_default": self.mem.cfg.token_budget,
        }
        base["recent_events"] = self.mem.store.recent_events(limit=12)
        return base

    def close(self) -> None:
        """Stop background sweeps and close the owned :class:`MemoryOS` handle."""
        self._stop_event.set()
        if self._compact_thread is not None:
            self._compact_thread.join(timeout=2.0)
            self._compact_thread = None
        if self._owns_mem:
            self.mem.close()


class _ChronoHTTPServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR permits duplicate binds on the same port.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, server_address: tuple[str, int], runtime: DaemonRuntime) -> None:
        self.runtime = runtime
        super().__init__(server_address, _ChronoHandler)


def _reject_json_constant(val: str) -> Any:
    raise ValueError(f"non-finite JSON constant not allowed: {val}")


class _ChronoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Route stdlib HTTP access logs to the ``chronohmg.daemon`` debug logger."""
        logger.debug("%s - %s", self.address_string(), format % args)

    @property
    def runtime(self) -> DaemonRuntime:
        """Return the shared :class:`DaemonRuntime` attached to the HTTP server."""
        return self.server.runtime  # type: ignore[attr-defined]

    def _send_json(self, status: int, payload: dict[str, Any], *, close_connection: bool = False) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if close_connection:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        self.runtime.record_request(is_error=(status >= 400))

    def _authorized(self) -> bool:
        expected = self.runtime.cfg.auth_token
        if not expected:
            return True
        auth = self.headers.get("Authorization", "")
        parts = auth.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        supplied = parts[1].strip()
        return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))

    def _drain_discard(self, length: int, cap_bytes: int) -> None:
        """Bounded read-and-discard so Windows HTTP clients receive 413 instead of TCP RST."""
        remaining = min(max(0, length), cap_bytes)
        if remaining <= 0:
            return
        prev_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(1.0)
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65_536))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass
        finally:
            try:
                self.connection.settimeout(prev_timeout)
            except OSError:
                pass

    def _read_json_body(self) -> tuple[dict[str, Any] | None, tuple[int, dict[str, Any]] | None, bool]:
        te = self.headers.get("Transfer-Encoding")
        if te and te.strip().lower() != "identity":
            return (
                None,
                (HTTPStatus.BAD_REQUEST, {"error": "unsupported Transfer-Encoding; send Content-Length"}),
                True,
            )
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return {}, None, False
        try:
            length = int(raw_len)
        except ValueError:
            return None, (HTTPStatus.BAD_REQUEST, {"error": "invalid Content-Length header"}), True
        if length < 0:
            return None, (HTTPStatus.BAD_REQUEST, {"error": "negative Content-Length"}), True
        if length > self.runtime.cfg.max_request_bytes:
            cap = max(4 * self.runtime.cfg.max_request_bytes, 4_194_304)
            self._drain_discard(length, cap)
            return (
                None,
                (
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": f"payload exceeds {self.runtime.cfg.max_request_bytes} bytes"},
                ),
                True,
            )
        if length == 0:
            return {}, None, False
        raw = self.rfile.read(length)
        if len(raw) < length:
            return None, (HTTPStatus.BAD_REQUEST, {"error": "incomplete request body"}), True
        try:
            parsed = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return None, (HTTPStatus.BAD_REQUEST, {"error": f"invalid JSON body: {exc}"}), False
        if not isinstance(parsed, dict):
            return None, (HTTPStatus.BAD_REQUEST, {"error": "JSON body must be an object"}), False
        return parsed, None, False

    def _dispatch_error(self, exc: Exception) -> None:
        if isinstance(exc, SecretDetectedError):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "secret_blocked", "rules": exc.rules},
            )
            return
        if isinstance(exc, RuntimeError) and "Rate limit exceeded" in str(exc):
            self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": str(exc)})
            return
        if isinstance(exc, (ValueError, ChronoHMGError)):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        logger.exception("unhandled daemon request error")
        self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal server error"})

    def do_GET(self) -> None:  # noqa: N802
        """Handle read-only daemon endpoints (``/health``, ``/v1/stats``, ``/v1/scopes``, etc.)."""
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "version": __version__,
                    "uptime_sec": round(self.runtime.uptime_seconds(), 2),
                    "db_path": self.runtime.mem.store.db_path,
                },
            )
            return

        if not self._authorized():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "missing or invalid bearer token"})
            return

        try:
            if path == "/v1/stats":
                self._send_json(HTTPStatus.OK, self.runtime.stats_payload())
                return

            if path == "/v1/scopes":
                self._send_json(HTTPStatus.OK, {"scopes": self.runtime.mem.store.list_scopes()})
                return

            if path == "/v1/events":
                try:
                    limit = max(1, min(200, int(qs.get("limit", ["25"])[0])))
                except ValueError:
                    limit = 25
                self._send_json(HTTPStatus.OK, {"events": self.runtime.mem.store.recent_events(limit=limit)})
                return

            if path.startswith("/v1/blame/"):
                mem_id = unquote(path[len("/v1/blame/") :]).strip()
                info = self.runtime.mem.blame(mem_id)
                if info is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {mem_id}"})
                    return
                self._send_json(HTTPStatus.OK, asdict(info))
                return

            if path == "/v1/timetravel":
                if "tau" not in qs:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "missing required query parameter 'tau'"})
                    return
                tau = float(qs["tau"][0])
                if not math.isfinite(tau):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'tau' must be a finite number"})
                    return
                scope = qs.get("scope", [self.runtime.cfg.default_scope])[0]
                nodes = self.runtime.mem.snapshot_at(tau, scope=scope)
                self._send_json(
                    HTTPStatus.OK,
                    {"tau": tau, "scope": scope, "nodes": [n.to_public_dict() for n in nodes]},
                )
                return

            if path == "/v1/verify-archive":
                ok, count, msg = self.runtime.mem.verify_archive()
                self._send_json(HTTPStatus.OK, {"ok": ok, "records": count, "message": msg})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
        except Exception as exc:
            self._dispatch_error(exc)

    def do_POST(self) -> None:  # noqa: N802
        """Handle authenticated JSON POST endpoints (ingest, recall, feedback, replace, rollback, compact)."""
        if not self._authorized():
            # Close connection so an unread POST body cannot desync HTTP/1.1 keep-alive.
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "missing or invalid bearer token"},
                close_connection=True,
            )
            return

        body, err, close_conn = self._read_json_body()
        if err is not None:
            self._send_json(err[0], err[1], close_connection=close_conn)
            return
        assert body is not None

        path = urlparse(self.path).path
        mem = self.runtime.mem
        try:
            if path == "/v1/ingest":
                text = body.get("text")
                if not isinstance(text, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'text' string is required"})
                    return
                turn_id = body.get("turn_id")
                hint_slot = body.get("hint_slot")
                if turn_id is not None and not isinstance(turn_id, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' must be a string or null"})
                    return
                if hint_slot is not None and not isinstance(hint_slot, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'hint_slot' must be a string or null"})
                    return
                res = mem.ingest(
                    text,
                    turn_id=turn_id,
                    scope=str(body.get("scope", self.runtime.cfg.default_scope)),
                    agent_id=str(body.get("agent_id", "http")),
                    source_tier=str(body.get("source_tier", "explicit")),
                    hint_slot=hint_slot,
                )
                self._send_json(HTTPStatus.OK, asdict(res))
                return

            if path == "/v1/recall":
                query = body.get("query")
                if not isinstance(query, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'query' string is required"})
                    return
                raw_budget = body.get("budget")
                if raw_budget is None:
                    budget_val: int | None = None
                elif isinstance(raw_budget, bool):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'budget' must be an integer >= 0"})
                    return
                else:
                    budget_val = int(raw_budget)
                    if budget_val < 0:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'budget' must be >= 0"})
                        return
                res = mem.recall(
                    query,
                    scope=str(body.get("scope", self.runtime.cfg.default_scope)),
                    budget=budget_val,
                    fmt=str(body.get("fmt", "markdown")),
                    force_retrieve=bool(body.get("force_retrieve", False)),
                )
                self._send_json(HTTPStatus.OK, asdict(res))
                return

            if path == "/v1/feedback":
                mem_id = body.get("mem_id")
                direction = body.get("direction")
                if not isinstance(mem_id, str) or direction not in ("+", "-"):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "'mem_id' string and 'direction' ('+' or '-') are required"},
                    )
                    return
                raw_weight = body.get("weight", 1.0)
                if isinstance(raw_weight, bool):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'weight' must be a finite number > 0"})
                    return
                weight = float(raw_weight)
                if not math.isfinite(weight) or weight <= 0.0:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'weight' must be a finite number > 0"})
                    return
                turn_id = body.get("turn_id")
                if turn_id is not None and not isinstance(turn_id, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' must be a string or null"})
                    return
                updated = mem.record_feedback(
                    mem_id,
                    direction,
                    weight=weight,
                    turn_id=turn_id,
                    agent_id=str(body.get("agent_id", "http")),
                )
                if updated is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {mem_id}"})
                    return
                self._send_json(HTTPStatus.OK, updated.to_public_dict())
                return

            if path == "/v1/replace":
                slot_or_id = body.get("slot_or_id")
                new_text = body.get("new_text")
                if not isinstance(slot_or_id, str) or not isinstance(new_text, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'slot_or_id' and 'new_text' are required"})
                    return
                turn_id = body.get("turn_id")
                if turn_id is not None and not isinstance(turn_id, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' must be a string or null"})
                    return
                act = mem.replace(
                    slot_or_id,
                    new_text,
                    turn_id=turn_id,
                    scope=str(body.get("scope", self.runtime.cfg.default_scope)),
                    agent_id=str(body.get("agent_id", "http")),
                    category=str(body.get("category", "Project")),
                )
                self._send_json(HTTPStatus.OK, asdict(act))
                return

            if path == "/v1/rollback":
                turn_id = body.get("turn_id")
                if not isinstance(turn_id, str) or not turn_id.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' string is required"})
                    return
                rep = mem.rollback_tainted(turn_id, dry_run=bool(body.get("dry_run", True)))
                self._send_json(HTTPStatus.OK, asdict(rep))
                return

            if path == "/v1/compact":
                rep = mem.compact(force=bool(body.get("force", False)))
                self._send_json(HTTPStatus.OK, asdict(rep))
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
        except Exception as exc:
            self._dispatch_error(exc)


def create_http_server(
    daemon_cfg: DaemonConfig,
    mem: MemoryOS | None = None,
) -> tuple[ThreadingHTTPServer, DaemonRuntime]:
    """Create a configured localhost ``ThreadingHTTPServer`` and its :class:`DaemonRuntime`."""
    runtime = DaemonRuntime(daemon_cfg, mem=mem)
    server = _ChronoHTTPServer((daemon_cfg.host, daemon_cfg.port), runtime)
    # Reflect ephemeral port 0 back into cfg.base_url
    runtime.cfg.port = int(server.server_address[1])
    return server, runtime
