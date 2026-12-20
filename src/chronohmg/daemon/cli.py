"""CLI entrypoint for ``chronohmgd`` (``serve``, ``mcp``, ``top``, ``ping``, ``init-config``)."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

from .. import __version__
from ..config import ChronoConfig
from ..models import ChronoHMGError
from ..mos import MemoryOS
from .config import DaemonConfig
from .dashboard import run_dashboard
from .http_server import create_http_server
from .mcp_server import MCPServer, daemon_is_alive


def build_ide_configs(daemon_url: str, *, db_path: str) -> dict[str, dict[str, object]]:
    """Generate ready-to-paste MCP client JSON snippets for major coding-agent IDEs."""
    entry = {
        "command": "chronohmgd",
        "args": ["mcp", "--url", daemon_url, "--db", db_path],
    }
    return {
        "claude_desktop": {"mcpServers": {"chronohmg": entry}},
        "cursor": {"mcpServers": {"chronohmg": entry}},
        "antigravity": {"mcpServers": {"chronohmg": entry}},
        "opencode": {
            "mcp": {
                "chronohmg": {
                    "type": "local",
                    "command": ["chronohmgd", "mcp", "--url", daemon_url, "--db", db_path],
                    "enabled": True,
                }
            }
        },
    }


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for the ``chronohmgd`` local Memory Kernel Daemon CLI."""
    parser = argparse.ArgumentParser(
        prog="chronohmgd",
        description="ChronoHMG Memory Kernel Daemon (HTTP + MCP + Live Terminal Dashboard)",
    )
    parser.add_argument("--version", action="version", version=f"chronohmgd {__version__}")
    parser.add_argument("--config", default=None, help="Optional JSON config path")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_s = sub.add_parser("serve", help="Run the localhost HTTP JSON memory daemon")
    p_s.add_argument("--host", default=None)
    p_s.add_argument("--port", type=int, default=None)
    p_s.add_argument("--db", default=None)
    p_s.add_argument("--cold-log", default=None)
    p_s.add_argument("--budget", type=int, default=None)
    p_s.add_argument("--token", default=None, help="Optional Bearer token (or CHRONOHMGD_AUTH_TOKEN)")
    p_s.add_argument("--compact-interval", type=float, default=None, help="Background compaction seconds (0=off)")

    p_m = sub.add_parser("mcp", help="Run MCP JSON-RPC 2.0 stdio server (proxies live daemon if running)")
    p_m.add_argument("--url", default=None, help="Daemon HTTP URL (auto-proxies if alive)")
    p_m.add_argument("--db", default=None, help="Fallback SQLite DB path for standalone embedded mode")
    p_m.add_argument("--scope", default=None, help="Default namespace scope")
    p_m.add_argument("--token", default=None, help="Optional Bearer token for daemon proxy mode")
    p_m.add_argument("--standalone", action="store_true", help="Force direct SQLite mode (skip HTTP probe)")

    p_t = sub.add_parser("top", help="Launch live htop-style terminal dashboard")
    p_t.add_argument("--url", default=None, help="Daemon HTTP URL (default: http://127.0.0.1:7437)")
    p_t.add_argument("--db", default=None, help="Read SQLite DB directly when daemon is offline")
    p_t.add_argument("--token", default=None)
    p_t.add_argument("--interval", type=float, default=1.0)
    p_t.add_argument("--once", action="store_true", help="Print a single dashboard frame and exit")

    p_p = sub.add_parser("ping", help="Check if chronohmgd serve is alive")
    p_p.add_argument("--url", default=None)

    p_i = sub.add_parser("init-config", help="Print ready-to-paste MCP configs for IDEs")
    p_i.add_argument("--url", default=None)
    p_i.add_argument("--db", default=None)

    args = parser.parse_args(argv)
    cfg = DaemonConfig.from_file(args.config).with_env_overrides() if args.config else DaemonConfig().with_env_overrides()

    try:
        if args.cmd == "serve":
            if args.host is not None:
                cfg.host = args.host
            if args.port is not None:
                cfg.port = args.port
            if args.db is not None:
                cfg.db_path = args.db
            if args.cold_log is not None:
                cfg.cold_log = args.cold_log
            if args.budget is not None:
                cfg.budget = args.budget
            if args.token is not None:
                cfg.auth_token = args.token or None
            if args.compact_interval is not None:
                cfg.compact_interval_sec = args.compact_interval
            cfg.validate()

            server, runtime = create_http_server(cfg)
            runtime.start_background_tasks()
            print(
                f"chronohmgd v{__version__} listening on {cfg.base_url} "
                f"(db={runtime.mem.store.db_path}, auth={'on' if cfg.auth_token else 'off'})",
                flush=True,
            )
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nShutting down chronohmgd...", flush=True)
            finally:
                server.server_close()
                runtime.close()
            return 0

        if args.cmd == "mcp":
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            scope = args.scope or cfg.default_scope
            token = args.token if args.token is not None else cfg.auth_token

            if not args.standalone and daemon_is_alive(url):
                print(f"[chronohmgd-mcp] proxying live daemon at {url}", file=sys.stderr, flush=True)
                srv = MCPServer(daemon_url=url, auth_token=token, default_scope=scope)
                srv.serve_stdio()
                return 0

            print(f"[chronohmgd-mcp] embedded WAL mode on {db}", file=sys.stderr, flush=True)
            with MemoryOS(
                db_path=db,
                cold_log=cfg.cold_log if db != ":memory:" else None,
                config=ChronoConfig(token_budget=cfg.budget, strict_scope=cfg.strict_scope),
            ) as mem:
                srv = MCPServer(mem=mem, default_scope=scope)
                srv.serve_stdio()
            return 0

        if args.cmd == "top":
            url = args.url or cfg.base_url
            token = args.token if args.token is not None else cfg.auth_token
            if args.db:
                return run_dashboard(db_path=args.db, interval=args.interval, once=args.once)
            return run_dashboard(daemon_url=url, auth_token=token, interval=args.interval, once=args.once)

        if args.cmd == "ping":
            url = (args.url or cfg.base_url).rstrip("/")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=2.0) as resp:
                    print(resp.read().decode("utf-8"))
                    return 0
            except (urllib.error.URLError, OSError) as exc:
                print(f"unreachable: {exc}", file=sys.stderr)
                return 1

        if args.cmd == "init-config":
            url = args.url or cfg.base_url
            db = args.db or cfg.db_path
            print(json.dumps(build_ide_configs(url, db_path=db), indent=2))
            return 0
    except (ValueError, ChronoHMGError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
