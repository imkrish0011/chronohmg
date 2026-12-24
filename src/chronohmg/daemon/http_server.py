"""Thread-safe zero-dependency localhost HTTP JSON server for ``chronohmgd``."""

from __future__ import annotations

import json
import logging
import math
import os
import queue
import threading
import time
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .. import __version__
from ..config import ChronoConfig
from ..models import ChronoHMGError, SecretDetectedError
from ..mos import MemoryOS
from .auth import (
    derive_ui_cookie_value,
    is_allowed_origin,
    is_json_content_type,
    is_loopback_hostname,
    load_or_create_token,
    verify_secret,
)
from .config import DaemonConfig
from .scope import sanitize_scope
from .tracker import AgentActivityTracker, db_footprint, derive_checkpoint_path

_LOOPBACK_BIND_HOSTS = {"127.0.0.1", "localhost", "::1"}
_ALLOWED_HTTP_SOURCE_TIERS = {"inferred", "untrusted"}
_LOCAL_TRUSTED_TIERS = {"explicit", "inferred", "untrusted"}
_UNTRUSTED_WEB_AGENTS = {"web", "web-ui", "browser", "webpage", "crawler", "scraper", "fetch"}
_UI_COOKIE_NAME = "chronohmg_session"

logger = logging.getLogger("chronohmg.daemon")

_UI_CSP = (
    "default-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; "
    "img-src 'self' data:; "
    "base-uri 'none'; "
    "frame-ancestors 'none';"
)
_FALLBACK_UI_HTML = (
    "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
    "<title>chronohmgd</title></head>"
    "<body style='font-family:system-ui,sans-serif;background:#0B0B0B;color:#EDEBE4;padding:2rem'>"
    "<h1>chronohmgd</h1><p>Web UI module is not available yet.</p>"
    "</body></html>"
)


class DaemonRuntime:
    """Owns the shared :class:`MemoryOS` kernel, activity tracker, uptime counter, and compaction loop."""

    def __init__(self, daemon_cfg: DaemonConfig, mem: MemoryOS | None = None) -> None:
        daemon_cfg.validate()
        self.cfg = daemon_cfg
        tok, tok_path = load_or_create_token(daemon_cfg.db_path, explicit_token=daemon_cfg.auth_token)
        self.auth_token: str = tok
        self.token_path: Path | None = tok_path
        self.ui_cookie_value: str = derive_ui_cookie_value(tok)
        self.cfg.auth_token = tok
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
        self.checkpoint_path: Path | None = derive_checkpoint_path(self.mem.store.db_path)
        self.tracker = AgentActivityTracker(
            max_events=daemon_cfg.max_handoff_events,
            checkpoint_path=self.checkpoint_path,
            store=self.mem.store,
        )
        self._req_lock = threading.Lock()
        self._http_requests = 0
        self._http_errors = 0
        self._stop_event = threading.Event()
        self._compact_thread: threading.Thread | None = None
        self._cfg_clients_cache: tuple[float, list[str]] = (0.0, [])

    def configured_clients(self, *, ttl_sec: float = 5.0) -> list[str]:
        """Return locally configured MCP client IDs with a short cache to keep polling cheap."""
        now = time.monotonic()
        ts, cached = self._cfg_clients_cache
        if ts > 0.0 and (now - ts) < ttl_sec:
            return list(cached)
        detected: list[str]
        try:
            from .doctor import detect_configured_clients

            detected = detect_configured_clients()
        except Exception:  # pragma: no cover - defensive read-only probe
            detected = []
        self._cfg_clients_cache = (now, detected)
        return list(detected)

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

    def footprint_payload(self) -> dict[str, int]:
        """Return disk footprint byte metrics for SQLite DB, WAL, cold archive, and checkpoints."""
        return db_footprint(
            self.mem.store.db_path,
            self.mem.store.cold_log,
            self.checkpoint_path,
        )

    def stats_payload(self) -> dict[str, Any]:
        """Build the full JSON snapshot consumed by ``/v1/stats``, ``/ui``, and ``chronohmgd top``."""
        with self._req_lock:
            reqs = self._http_requests
            errs = self._http_errors
        base: dict[str, Any] = self.mem.stats()
        agents = self.tracker.list_agents()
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
            "auto_scope": self.cfg.auto_scope,
        }
        base["footprint"] = self.footprint_payload()
        base["connected_agents_count"] = len(agents)
        base["recent_events"] = self.mem.store.recent_events(limit=12)
        return base

    def close(self) -> None:
        """Stop background sweeps and close the owned :class:`MemoryOS` handle."""
        self._stop_event.set()
        if self._compact_thread is not None:
            self._compact_thread.join(timeout=2.0)
            self._compact_thread = None
        if self._owns_mem:
            try:
                self.mem.persist_stats()
            except Exception:  # pragma: no cover
                pass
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


def _parse_non_neg_int(raw: Any, field_name: str, default: int | None = None) -> int | None:
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"'{field_name}' must be an integer >= 0")
    if isinstance(raw, float) and not math.isfinite(raw):
        raise ValueError(f"'{field_name}' must be a finite integer >= 0")
    val = int(raw)
    if val < 0:
        raise ValueError(f"'{field_name}' must be >= 0")
    return val


def _validate_str_list(raw: Any, field_name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"'{field_name}' must be a list of strings")
    return list(raw)


class _ChronoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Route stdlib HTTP access logs to the ``chronohmg.daemon`` debug logger."""
        logger.debug("%s - %s", self.address_string(), format % args)

    @property
    def runtime(self) -> DaemonRuntime:
        """Return the shared :class:`DaemonRuntime` attached to the HTTP server."""
        runtime: DaemonRuntime = self.server.runtime  # type: ignore[attr-defined]
        return runtime

    def _resolve_agent_id(
        self,
        body: dict[str, Any] | None = None,
        *,
        query_val: str | None = None,
        default: str = "http",
    ) -> str:
        if body is not None:
            raw = body.get("agent_id")
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        if query_val and query_val.strip():
            return query_val.strip()
        hdr = self.headers.get("X-ChronoHMG-Agent", "").strip()
        if hdr:
            return hdr
        return default

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        close_connection: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        if close_connection:
            if not getattr(self, "_body_consumed", False) and self.command in ("POST", "PUT", "PATCH", "DELETE"):
                self._drain_unread_buffered()
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        self.runtime.record_request(is_error=(status >= 400))

    def _send_sse_stream(self, *, heartbeat_sec: float = 15.0) -> None:
        """Stream live Server-Sent Events (``snapshot``, ``activity``, ``handoff``, keepalive)."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()

        def _emit(event_name: str, data: dict[str, Any]) -> bool:
            chunk = f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
            try:
                self.wfile.write(chunk)
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return False

        sub = self.runtime.tracker.subscribe()
        try:
            init_payload = {
                "stats": self.runtime.stats_payload(),
                "agents": self.runtime.tracker.list_agents(),
                "configured_clients": self.runtime.configured_clients(),
            }
            if not _emit("snapshot", init_payload):
                return
            stop_ev = self.runtime._stop_event
            while not stop_ev.is_set():
                try:
                    msg = sub.get(timeout=min(heartbeat_sec, 1.0))
                    if not _emit(str(msg.get("type", "update")), dict(msg.get("data") or {})):
                        return
                except queue.Empty:
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        return
        finally:
            self.runtime.tracker.unsubscribe(sub)

    def _send_html(self, status: int, html: str, *, set_ui_cookie: bool = False) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", _UI_CSP)
        self.send_header("Cache-Control", "no-store")
        if set_ui_cookie:
            cookie_val = f"{_UI_COOKIE_NAME}={self.runtime.ui_cookie_value}; HttpOnly; SameSite=Strict; Path=/"
            self.send_header("Set-Cookie", cookie_val)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        self.runtime.record_request(is_error=(status >= 400))

    def _is_loopback_bind(self) -> bool:
        return self.runtime.cfg.host.strip().lower() in _LOOPBACK_BIND_HOSTS

    def _check_request_security(self, *, require_json: bool = False) -> bool:
        """Enforce loopback Host allowlist, Origin/Sec-Fetch-Site CSRF guards, and JSON Content-Type."""
        if self._is_loopback_bind():
            host_hdr = self.headers.get("Host")
            if host_hdr is not None and not is_loopback_hostname(host_hdr):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden Host header"}, close_connection=True)
                return False
        sfs = self.headers.get("Sec-Fetch-Site", "").strip().lower()
        if sfs == "cross-site":
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "cross-site request forbidden"}, close_connection=True)
            return False
        origin = self.headers.get("Origin")
        if origin and not is_allowed_origin(origin, allowed_port=self.runtime.cfg.port):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden Origin header"}, close_connection=True)
            return False
        if require_json and not is_json_content_type(self.headers.get("Content-Type")):
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "Content-Type must be application/json"},
                close_connection=True,
            )
            return False
        return True

    def _auth_kind(self) -> str | None:
        """Return ``'bearer'``, ``'cookie'``, or ``None`` after constant-time verification."""
        auth = self.headers.get("Authorization", "")
        parts = auth.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            supplied = parts[1].strip()
            if verify_secret(supplied, self.runtime.auth_token):
                return "bearer"
            return None
        cookie_hdr = self.headers.get("Cookie", "")
        if cookie_hdr:
            for item in cookie_hdr.split(";"):
                if "=" not in item:
                    continue
                k, v = item.split("=", 1)
                if k.strip() == _UI_COOKIE_NAME and verify_secret(v.strip(), self.runtime.ui_cookie_value):
                    return "cookie"
        return None

    def _authorized(self, *, is_write: bool = False) -> bool:
        kind = self._auth_kind()
        if kind is None:
            return False
        if is_write and kind == "cookie" and self.headers.get("X-ChronoHMG-UI", "").strip() != "1":
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "missing X-ChronoHMG-UI header for cookie-authenticated write"},
                close_connection=True,
            )
            return False
        return True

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

    def _drain_unread_buffered(self, cap_bytes: int = 65_536) -> None:
        """Short-timeout drain of already-sent request bytes to avoid TCP RST on early error close."""
        if not (self.headers.get("Transfer-Encoding") or self.headers.get("Content-Length")):
            return
        prev_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(0.05)
            if hasattr(self.rfile, "read1"):
                self.rfile.read1(cap_bytes)
        except OSError:
            pass
        finally:
            try:
                self.connection.settimeout(prev_timeout)
            except OSError:
                pass
        self._body_consumed = True

    def _read_json_body(self) -> tuple[dict[str, Any] | None, tuple[int, dict[str, Any]] | None, bool]:
        te = self.headers.get("Transfer-Encoding")
        if te and te.strip().lower() != "identity":
            self._drain_unread_buffered()
            return (
                None,
                (HTTPStatus.BAD_REQUEST, {"error": "unsupported Transfer-Encoding; send Content-Length"}),
                True,
            )
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            self._body_consumed = True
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
            self._body_consumed = True
            return (
                None,
                (
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": f"payload exceeds {self.runtime.cfg.max_request_bytes} bytes"},
                ),
                True,
            )
        if length == 0:
            self._body_consumed = True
            return {}, None, False
        raw = self.rfile.read(length)
        self._body_consumed = True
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

    def _render_ui_html(self) -> str:
        try:
            from .web_ui import render_brain_ui
        except ImportError:
            return _FALLBACK_UI_HTML
        return render_brain_ui(version=__version__)

    def _run_sync(
        self,
        repo_dir: str,
        *,
        scope: str | None,
        budget: int,
        dry_run: bool = False,
        targets: tuple[str, ...] | list[str] | None = None,
    ) -> dict[str, Any]:
        target_path = Path(repo_dir).expanduser()
        if not target_path.exists() or not target_path.is_dir():
            raise ValueError(f"'repo_dir' must be an existing directory: {repo_dir}")
        from .sync import sync_repo_files

        kwargs: dict[str, Any] = {
            "tracker": self.runtime.tracker,
            "repo_dir": target_path,
            "scope": scope,
            "budget": budget,
            "dry_run": dry_run,
        }
        if targets is not None:
            kwargs["targets"] = tuple(targets)
        return sync_repo_files(self.runtime.mem, **kwargs)

    def do_OPTIONS(self) -> None:  # noqa: N802
        """Reject cross-origin CORS preflights cleanly (no CORS headers granted)."""
        self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "cross-origin requests are not allowed"}, close_connection=True)

    def do_GET(self) -> None:  # noqa: N802
        """Handle read-only daemon endpoints (``/``, ``/ui``, ``/health``, ``/v1/*``)."""
        if not self._check_request_security(require_json=False):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "version": __version__})
            return

        if path in ("/", "/ui"):
            grant_cookie = self._auth_kind() == "bearer"
            self._send_html(HTTPStatus.OK, self._render_ui_html(), set_ui_cookie=grant_cookie)
            return

        if not self._authorized(is_write=False):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "missing or invalid bearer token"})
            return

        try:
            if path == "/v1/stats":
                self._send_json(HTTPStatus.OK, self.runtime.stats_payload())
                return

            if path == "/v1/agents":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "agents": self.runtime.tracker.list_agents(),
                        "configured_clients": self.runtime.configured_clients(),
                        "footprint": self.runtime.footprint_payload(),
                    },
                )
                return

            if path == "/v1/scopes":
                self._send_json(HTTPStatus.OK, {"scopes": self.runtime.mem.store.list_scopes()})
                return

            if path == "/v1/events":
                try:
                    ev_limit = max(1, min(self.runtime.tracker.max_events, int(qs.get("limit", ["50"])[0])))
                except ValueError:
                    ev_limit = 50
                ev_scope = qs.get("scope", [None])[0]
                agent_filter = qs.get("agent_id", [None])[0]
                events = self.runtime.tracker.recent_events(
                    limit=ev_limit,
                    scope=ev_scope,
                    agent_id=agent_filter,
                )
                if not events and ev_scope is None and agent_filter is None:
                    events = self.runtime.mem.store.recent_events(limit=ev_limit)
                self._send_json(HTTPStatus.OK, {"events": events})
                return

            if path == "/v1/handoff":
                t0 = time.perf_counter()
                ho_raw_scope = qs.get("scope", [self.runtime.cfg.default_scope])[0]
                ho_scope = sanitize_scope(ho_raw_scope)
                ho_budget = _parse_non_neg_int(qs.get("budget", [None])[0], "budget", default=480)
                assert ho_budget is not None
                next_agent = self._resolve_agent_id(
                    query_val=qs.get("next_agent", [None])[0],
                    default="next-agent",
                )
                raw_cwd = (
                    qs.get("cwd", [None])[0]
                    or qs.get("repo_dir", [None])[0]
                    or self.runtime.cfg.auto_sync_path
                )
                if raw_cwd and str(raw_cwd).strip():
                    target_dir = Path(str(raw_cwd).strip()).expanduser()
                    if target_dir.is_dir():
                        try:
                            from .harvester import harvest_latest_for_repo

                            harvest_latest_for_repo(
                                target_dir,
                                db_path=self.runtime.mem.store.db_path,
                                store=self.runtime.mem.store,
                                scope=ho_scope,
                            )
                        except Exception:
                            pass
                pkt = self.runtime.tracker.build_handoff_packet(
                    self.runtime.mem,
                    ho_scope,
                    budget=ho_budget,
                    next_agent=next_agent,
                )
                track_flag = qs.get("track", ["1"])[0].strip().lower()
                if track_flag not in ("0", "false", "no"):
                    has_cp = "yes" if pkt["checkpoint"] is not None else "no"
                    self.runtime.tracker.record(
                        agent_id=next_agent,
                        op="handoff_resume",
                        scope=ho_scope,
                        summary=f"resume rules={pkt['rules_count']} checkpoint={has_cp}",
                        tokens_used=pkt["tokens_used"],
                        latency_ms=(time.perf_counter() - t0) * 1000.0,
                        ok=True,
                    )
                self._send_json(HTTPStatus.OK, pkt)
                return

            if path.startswith("/v1/blame/"):
                blame_mem_id = unquote(path[len("/v1/blame/") :]).strip()
                info = self.runtime.mem.blame(blame_mem_id)
                if info is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {blame_mem_id}"})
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
                tt_scope = sanitize_scope(qs.get("scope", [self.runtime.cfg.default_scope])[0])
                tt_nodes = self.runtime.mem.snapshot_at(tau, scope=tt_scope)
                self._send_json(
                    HTTPStatus.OK,
                    {"tau": tau, "scope": tt_scope, "nodes": [n.to_public_dict() for n in tt_nodes]},
                )
                return

            if path == "/v1/stream":
                self._send_sse_stream()
                return

            if path == "/v1/clients":
                from .clients import get_client_statuses

                self._send_json(HTTPStatus.OK, {"clients": get_client_statuses()})
                return

            if path == "/v1/handoff/timeline":
                try:
                    tl_limit = max(1, min(100, int(qs.get("limit", ["20"])[0])))
                except ValueError:
                    tl_limit = 20
                tl_scope = qs.get("scope", [None])[0]
                self._send_json(
                    HTTPStatus.OK,
                    {"timeline": self.runtime.tracker.handoff_timeline(limit=tl_limit, scope=tl_scope)},
                )
                return

            if path == "/v1/nodes":
                nodes_raw_scope = qs.get("scope", [None])[0]
                st_filter = qs.get("state", [None])[0]
                cat_filter = qs.get("category", [None])[0]
                try:
                    nodes_limit = max(1, min(5000, int(qs.get("limit", ["100"])[0])))
                except ValueError:
                    nodes_limit = 100
                layer_raw = qs.get("layer", ["0"])[0]
                layer_val: int | None = None if layer_raw in ("all", "none", "") else int(layer_raw)
                listed_nodes = self.runtime.mem.list_nodes(
                    scope=sanitize_scope(nodes_raw_scope) if nodes_raw_scope else None,
                    state=st_filter if (st_filter and st_filter != "all") else None,
                    category=cat_filter or None,
                    layer=layer_val,
                    limit=nodes_limit,
                )
                self._send_json(HTTPStatus.OK, {"nodes": [n.to_public_dict() for n in listed_nodes]})
                return

            if path.startswith("/v1/nodes/"):
                node_mem_id = unquote(path[len("/v1/nodes/") :]).strip()
                node = self.runtime.mem.store.get_node(node_mem_id)
                if node is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {node_mem_id}"})
                    return
                self._send_json(HTTPStatus.OK, {"node": node.to_public_dict()})
                return

            if path == "/v1/export":
                export_raw_scope = qs.get("scope", [None])[0]
                inc_arch = qs.get("include_archived", ["0"])[0].strip().lower() in ("1", "true", "yes")
                snap = self.runtime.mem.export_snapshot(
                    scope=sanitize_scope(export_raw_scope) if export_raw_scope else None,
                    include_archived=inc_arch,
                )
                self._send_json(HTTPStatus.OK, snap)
                return

            if path == "/v1/verify-archive":
                ok, count, msg = self.runtime.mem.verify_archive()
                self._send_json(HTTPStatus.OK, {"ok": ok, "records": count, "message": msg})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
        except Exception as exc:
            self._dispatch_error(exc)

    def do_DELETE(self) -> None:  # noqa: N802
        """Handle authenticated DELETE endpoints (``/v1/nodes/<mem_id>``)."""
        self._body_consumed = False
        if not self._check_request_security(require_json=False):
            return
        kind = self._auth_kind()
        if kind is None:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "missing or invalid bearer token"}, close_connection=True)
            return
        if kind == "cookie" and self.headers.get("X-ChronoHMG-UI", "").strip() != "1":
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "missing X-ChronoHMG-UI header"}, close_connection=True)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path.startswith("/v1/nodes/"):
            mem_id = unquote(path[len("/v1/nodes/") :]).strip()
            agent_id = self._resolve_agent_id(query_val=qs.get("agent_id", [None])[0], default="http")
            reason = qs.get("reason", ["user_deleted"])[0]
            removed = self.runtime.mem.delete(mem_id, agent_id=agent_id, reason=reason)
            if not removed:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {mem_id}"})
                return
            self.runtime.tracker.record(agent_id=agent_id, op="delete", scope="global", summary=f"deleted {mem_id}", ok=True)
            self.runtime.mem.persist_stats()
            self._send_json(HTTPStatus.OK, {"ok": True, "mem_id": mem_id, "deleted": True})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})

    def do_POST(self) -> None:  # noqa: N802
        """Handle authenticated JSON POST endpoints (auth/session, ingest, recall, feedback, handoff, sync)."""
        self._body_consumed = False
        if not self._check_request_security(require_json=True):
            return
        path = urlparse(self.path).path
        if path == "/v1/auth/session":
            body, err, close_conn = self._read_json_body()
            if err is not None:
                self._send_json(err[0], err[1], close_connection=close_conn)
                return
            assert body is not None
            supplied = ""
            raw_tok = body.get("token")
            if isinstance(raw_tok, str) and raw_tok.strip():
                supplied = raw_tok.strip()
            else:
                auth = self.headers.get("Authorization", "")
                parts = auth.split(None, 1)
                if len(parts) == 2 and parts[0].lower() == "bearer":
                    supplied = parts[1].strip()
            if not supplied or not verify_secret(supplied, self.runtime.auth_token):
                self._send_json(
                    HTTPStatus.UNAUTHORIZED,
                    {"error": "missing or invalid bearer token"},
                    close_connection=True,
                )
                return
            cookie_val = f"{_UI_COOKIE_NAME}={self.runtime.ui_cookie_value}; HttpOnly; SameSite=Strict; Path=/"
            self._send_json(
                HTTPStatus.OK,
                {"ok": True},
                extra_headers={"Set-Cookie": cookie_val},
            )
            return

        kind = self._auth_kind()
        if kind is None:
            try:
                raw_len = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                raw_len = 0
            self._drain_discard(raw_len, 256 * 1024)
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "missing or invalid bearer token"},
                close_connection=True,
            )
            return
        if kind == "cookie" and self.headers.get("X-ChronoHMG-UI", "").strip() != "1":
            try:
                raw_len = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                raw_len = 0
            self._drain_discard(raw_len, 256 * 1024)
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "missing X-ChronoHMG-UI header for cookie-authenticated write"},
                close_connection=True,
            )
            return

        body, err, close_conn = self._read_json_body()
        if err is not None:
            self._send_json(err[0], err[1], close_connection=close_conn)
            return
        assert body is not None

        mem = self.runtime.mem
        t0 = time.perf_counter()
        agent_id = self._resolve_agent_id(body, default="http")
        scope_for_err = sanitize_scope(str(body.get("scope", self.runtime.cfg.default_scope)))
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
                scope = sanitize_scope(str(body.get("scope", self.runtime.cfg.default_scope)))
                scope_for_err = scope
                # Security invariant: only non-browser, bearer-authenticated local callers may write
                # explicit/confirmed memories. Cookie/web/Origin/untrusted callers stay inferred/untrusted.
                is_web_or_browser = (
                    kind != "bearer"
                    or bool(self.headers.get("Origin"))
                    or bool(self.headers.get("Sec-Fetch-Site"))
                    or self.headers.get("X-ChronoHMG-UI", "").strip() == "1"
                    or agent_id.strip().lower() in _UNTRUSTED_WEB_AGENTS
                )
                requested_tier = str(body.get("source_tier", "inferred")).strip().lower()
                if is_web_or_browser:
                    effective_tier = requested_tier if requested_tier in _ALLOWED_HTTP_SOURCE_TIERS else "inferred"
                elif requested_tier == "confirmed":
                    # Callers cannot self-grant 'confirmed'; confirmation requires a deliberate user action.
                    effective_tier = "explicit"
                else:
                    effective_tier = requested_tier if requested_tier in _LOCAL_TRUSTED_TIERS else "inferred"
                ing_res = mem.ingest(
                    text,
                    turn_id=turn_id,
                    scope=scope,
                    agent_id=agent_id,
                    source_tier=effective_tier,
                    hint_slot=hint_slot,
                )
                status_tag = ing_res.actions[0].status if ing_res.actions else "noop"
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="ingest",
                    scope=scope,
                    summary=f"{status_tag}: {text}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                mem.persist_stats()
                out_ing = asdict(ing_res)
                out_ing["effective_source_tier"] = effective_tier
                self._send_json(HTTPStatus.OK, out_ing)
                return

            if path == "/v1/recall":
                query = body.get("query")
                if not isinstance(query, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'query' string is required"})
                    return
                budget_val = _parse_non_neg_int(body.get("budget"), "budget", default=None)
                scope = sanitize_scope(str(body.get("scope", self.runtime.cfg.default_scope)))
                scope_for_err = scope
                recall_res = mem.recall(
                    query,
                    scope=scope,
                    budget=budget_val,
                    fmt=str(body.get("fmt", "markdown")),
                    force_retrieve=bool(body.get("force_retrieve", False)),
                )
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="recall",
                    scope=scope,
                    summary=query,
                    tokens_used=recall_res.tokens_used,
                    bypassed=recall_res.bypassed,
                    latency_ms=recall_res.latency_ms,
                    ok=True,
                )
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, asdict(recall_res))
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
                if isinstance(raw_weight, bool) or not isinstance(raw_weight, (int, float)):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'weight' must be a finite number > 0"})
                    return
                weight = float(raw_weight)
                if not math.isfinite(weight) or weight <= 0.0:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'weight' must be a finite number > 0"})
                    return
                fb_turn_id = body.get("turn_id")
                if fb_turn_id is not None and not isinstance(fb_turn_id, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' must be a string or null"})
                    return
                updated = mem.record_feedback(
                    mem_id,
                    direction,
                    weight=weight,
                    turn_id=fb_turn_id,
                    agent_id=agent_id,
                )
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="feedback",
                    scope=updated.scope if updated is not None else self.runtime.cfg.default_scope,
                    summary=f"{direction} {mem_id} w={weight:g}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=(updated is not None),
                )
                if updated is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {mem_id}"})
                    return
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, updated.to_public_dict())
                return

            if path == "/v1/replace":
                slot_or_id = body.get("slot_or_id")
                new_text = body.get("new_text")
                if not isinstance(slot_or_id, str) or not isinstance(new_text, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'slot_or_id' and 'new_text' are required"})
                    return
                rep_turn_id = body.get("turn_id")
                if rep_turn_id is not None and not isinstance(rep_turn_id, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' must be a string or null"})
                    return
                rep_scope = sanitize_scope(str(body.get("scope", self.runtime.cfg.default_scope)))
                scope_for_err = rep_scope
                act = mem.replace(
                    slot_or_id,
                    new_text,
                    turn_id=rep_turn_id,
                    scope=rep_scope,
                    agent_id=agent_id,
                    category=str(body.get("category", "Project")),
                )
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="replace",
                    scope=rep_scope,
                    summary=f"{slot_or_id} -> {new_text}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, asdict(act))
                return

            if path == "/v1/rollback":
                rb_turn_id = body.get("turn_id")
                if not isinstance(rb_turn_id, str) or not rb_turn_id.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'turn_id' string is required"})
                    return
                dry_run = bool(body.get("dry_run", True))
                rb_rep = mem.rollback_tainted(rb_turn_id, dry_run=dry_run)
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="rollback",
                    scope=self.runtime.cfg.default_scope,
                    summary=f"turn={rb_turn_id} dry={dry_run} purged={len(rb_rep.purged)}",
                    latency_ms=rb_rep.latency_ms,
                    ok=True,
                )
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, asdict(rb_rep))
                return

            if path == "/v1/compact":
                compact_rep = mem.compact(force=bool(body.get("force", False)))
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="compact",
                    scope="global",
                    summary=f"evicted={compact_rep.evicted} cold={compact_rep.cold_total} hot={compact_rep.remaining_hot}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, asdict(compact_rep))
                return

            if path == "/v1/handoff":
                task = body.get("task", "")
                summary = body.get("summary", "")
                if not isinstance(task, str) or not isinstance(summary, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'task' and 'summary' must be strings"})
                    return
                if not task.strip() and not summary.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'task' or 'summary' is required"})
                    return
                next_steps = _validate_str_list(body.get("next_steps"), "next_steps")
                files_touched = _validate_str_list(body.get("files_touched"), "files_touched")
                blockers = _validate_str_list(body.get("blockers"), "blockers")
                raw_scope = body.get("scope", self.runtime.cfg.default_scope)
                if not isinstance(raw_scope, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'scope' must be a string"})
                    return
                scope = sanitize_scope(raw_scope)
                scope_for_err = scope
                handoff_agent = self._resolve_agent_id(body, default=self.runtime.cfg.default_agent_id)
                sync_dir = body.get("sync_dir")
                if sync_dir is not None and not isinstance(sync_dir, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'sync_dir' must be a string or null"})
                    return
                sync_budget = _parse_non_neg_int(body.get("budget"), "budget", default=480)
                assert sync_budget is not None

                # Validate & block secrets BEFORE writing checkpoint or ingesting into MemoryOS.
                clock_before = float(mem.store.get_clock())
                cp = self.runtime.tracker.save_checkpoint(
                    scope=scope,
                    agent_id=handoff_agent,
                    task=task,
                    summary=summary,
                    next_steps=next_steps,
                    files_touched=files_touched,
                    blockers=blockers,
                    logical_clock=clock_before,
                    block_on_secret=True,
                    record_history=False,
                )
                ingest_text = f"{cp['task']}: {cp['summary']}" if (cp["task"] and cp["summary"]) else (cp["summary"] or cp["task"])
                ing_res = mem.ingest(
                    ingest_text,
                    scope=scope,
                    agent_id=handoff_agent,
                    source_tier="inferred",
                )
                # Keep checkpoint logical_clock aligned with post-ingest clock (record history once).
                cp = self.runtime.tracker.save_checkpoint(
                    scope=scope,
                    agent_id=handoff_agent,
                    task=cp["task"],
                    summary=cp["summary"],
                    next_steps=cp["next_steps"],
                    files_touched=cp["files_touched"],
                    blockers=cp["blockers"],
                    logical_clock=ing_res.tau,
                    block_on_secret=True,
                    record_history=True,
                )

                sync_out: dict[str, Any] | None = None
                effective_sync_dir = sync_dir or self.runtime.cfg.auto_sync_path
                if effective_sync_dir:
                    try:
                        sync_out = self._run_sync(
                            effective_sync_dir,
                            scope=scope,
                            budget=sync_budget,
                            dry_run=False,
                        )
                    except ImportError:
                        sync_out = {"ok": False, "error": "sync module unavailable"}

                self.runtime.tracker.record(
                    agent_id=handoff_agent,
                    op="handoff_save",
                    scope=scope,
                    summary=f"{cp['task']} | {cp['summary']}" if cp["task"] else cp["summary"],
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                resp_payload: dict[str, Any] = {
                    "ok": True,
                    "checkpoint": cp,
                    "ingest": asdict(ing_res),
                }
                if sync_out is not None:
                    resp_payload["sync"] = sync_out
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, resp_payload)
                return

            if path == "/v1/sync":
                repo_dir = body.get("repo_dir", self.runtime.cfg.auto_sync_path)
                if not isinstance(repo_dir, str) or not repo_dir.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'repo_dir' string is required"})
                    return
                raw_scope = body.get("scope")
                if raw_scope is not None and not isinstance(raw_scope, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'scope' must be a string or null"})
                    return
                scope_val = sanitize_scope(raw_scope) if raw_scope else None
                if scope_val:
                    scope_for_err = scope_val
                budget_val = _parse_non_neg_int(body.get("budget"), "budget", default=480)
                assert budget_val is not None
                dry_run = bool(body.get("dry_run", False))
                targets = body.get("targets")
                target_tuple = _validate_str_list(targets, "targets") if targets is not None else None
                try:
                    sync_res = self._run_sync(
                        repo_dir,
                        scope=scope_val,
                        budget=budget_val,
                        dry_run=dry_run,
                        targets=target_tuple,
                    )
                except ImportError:
                    self._send_json(HTTPStatus.NOT_IMPLEMENTED, {"error": "sync module unavailable"})
                    return
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="sync",
                    scope=scope_val or self.runtime.cfg.default_scope,
                    summary=f"sync repo={Path(repo_dir).name} dry={dry_run}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                self._send_json(HTTPStatus.OK, sync_res)
                return

            if path == "/v1/nodes/delete":
                mem_id = body.get("mem_id")
                if not isinstance(mem_id, str) or not mem_id.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'mem_id' string is required"})
                    return
                reason = str(body.get("reason", "user_deleted"))
                removed = mem.delete(mem_id.strip(), agent_id=agent_id, reason=reason)
                if not removed:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"memory not found: {mem_id}"})
                    return
                self.runtime.tracker.record(agent_id=agent_id, op="delete", scope=scope_for_err, summary=f"deleted {mem_id}", ok=True)
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, {"ok": True, "mem_id": mem_id.strip(), "deleted": True})
                return

            if path == "/v1/nodes/restore":
                mem_id = body.get("mem_id")
                if not isinstance(mem_id, str) or not mem_id.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'mem_id' string is required"})
                    return
                reason = str(body.get("reason", "user_undo"))
                restored = mem.restore(mem_id.strip(), agent_id=agent_id, reason=reason)
                if not restored:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"stale memory not found: {mem_id}"})
                    return
                self.runtime.tracker.record(agent_id=agent_id, op="restore", scope=scope_for_err, summary=f"restored {mem_id}", ok=True)
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, {"ok": True, "mem_id": mem_id.strip(), "restored": True})
                return

            if path == "/v1/nodes/delete-all":
                if not body.get("confirm"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "confirm=true is required for delete-all"})
                    return
                raw_scope = str(body.get("scope", self.runtime.cfg.default_scope))
                scope = sanitize_scope(raw_scope)
                nodes = mem.list_nodes(scope=scope, state="active", limit=100_000)
                removed_count = 0
                for n in nodes:
                    if n.scope == scope and mem.delete(n.id, agent_id=agent_id, reason="delete_all"):
                        removed_count += 1
                self.runtime.tracker.record(agent_id=agent_id, op="delete", scope=scope, summary=f"delete_all count={removed_count}", ok=True)
                mem.persist_stats()
                self._send_json(HTTPStatus.OK, {"ok": True, "scope": scope, "deleted": removed_count})
                return

            if path == "/v1/explain":
                query = body.get("query")
                if not isinstance(query, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'query' string is required"})
                    return
                budget_val = _parse_non_neg_int(body.get("budget"), "budget", default=None)
                top_k = _parse_non_neg_int(body.get("top_k"), "top_k", default=10)
                scope = sanitize_scope(str(body.get("scope", self.runtime.cfg.default_scope)))
                plan = mem.explain_recall(query, scope=scope, budget=budget_val, top_k=top_k or 10)
                self._send_json(HTTPStatus.OK, plan)
                return

            if path == "/v1/import":
                snapshot = body.get("snapshot", body)
                if not isinstance(snapshot, dict) or not isinstance(snapshot.get("nodes"), list):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "snapshot object with 'nodes' list is required"})
                    return
                # Security invariant: imported nodes over HTTP cannot self-claim explicit/confirmed trust.
                sanitized_nodes: list[Any] = []
                for item in snapshot["nodes"]:
                    if isinstance(item, dict):
                        copied = dict(item)
                        tier_val = str(copied.get("source_tier", "inferred")).lower()
                        copied["source_tier"] = tier_val if tier_val in _ALLOWED_HTTP_SOURCE_TIERS else "inferred"
                        sanitized_nodes.append(copied)
                    else:
                        sanitized_nodes.append(item)
                safe_snapshot = {**snapshot, "nodes": sanitized_nodes}
                import_rep = mem.import_snapshot(safe_snapshot, agent_id=agent_id)
                mem.persist_stats()
                self.runtime.tracker.record(
                    agent_id=agent_id,
                    op="ingest",
                    scope=scope_for_err,
                    summary=f"imported={import_rep['imported']} blocked={import_rep['blocked']} skipped={import_rep['skipped']}",
                    latency_ms=(time.perf_counter() - t0) * 1000.0,
                    ok=True,
                )
                self._send_json(HTTPStatus.OK, import_rep)
                return

            if path == "/v1/clients/connect":
                from .clients import connect_clients

                conn_targets = _validate_str_list(body.get("targets"), "targets") if body.get("targets") is not None else None
                conn_dry_run = bool(body.get("dry_run", False))
                repo_dir = body.get("repo_dir")
                connect_rep = connect_clients(
                    daemon_url=self.runtime.cfg.base_url,
                    db_path=self.runtime.mem.store.db_path,
                    targets=conn_targets,
                    repo_dir=str(repo_dir) if isinstance(repo_dir, str) and repo_dir.strip() else None,
                    dry_run=conn_dry_run,
                    probe_mcp=bool(body.get("probe_mcp", False)),
                )
                self.runtime._cfg_clients_cache = (0.0, [])
                self.runtime.tracker.notify("clients", {"action": "connect", "dry_run": conn_dry_run})
                self._send_json(HTTPStatus.OK, connect_rep)
                return

            if path == "/v1/clients/disconnect":
                from .clients import disconnect_clients

                disc_targets = _validate_str_list(body.get("targets"), "targets") if body.get("targets") is not None else None
                disc_dry_run = bool(body.get("dry_run", False))
                disconnect_rep = disconnect_clients(targets=disc_targets, dry_run=disc_dry_run)
                self.runtime._cfg_clients_cache = (0.0, [])
                self.runtime.tracker.notify("clients", {"action": "disconnect", "dry_run": disc_dry_run})
                self._send_json(HTTPStatus.OK, disconnect_rep)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown endpoint: {path}"})
        except SecretDetectedError as exc:
            self.runtime.tracker.record(
                agent_id=agent_id,
                op=path.rsplit("/", 1)[-1] or "write",
                scope=scope_for_err,
                summary=f"secret_blocked: {', '.join(exc.rules)}",
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                ok=False,
            )
            mem.persist_stats()
            self._dispatch_error(exc)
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
