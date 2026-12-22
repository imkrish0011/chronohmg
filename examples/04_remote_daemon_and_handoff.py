"""ChronoHMG v0.6.0 example: Ephemeral daemon, full remote HTTP parity, and handoff flow."""

from __future__ import annotations

from pathlib import Path
import tempfile
import threading

from chronohmg import ChronoMemory
from chronohmg.daemon.config import DaemonConfig
from chronohmg.daemon.http_server import create_http_server


def main() -> None:
    """Spin up an isolated localhost chronohmgd daemon and exercise full remote parity."""
    with tempfile.TemporaryDirectory(prefix="chronohmg_ex4_") as tmp:
        cfg = DaemonConfig(host="127.0.0.1", port=0, db_path=str(Path(tmp) / "brain.db"))
        server, runtime = create_http_server(cfg)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}"
            rem = ChronoMemory.remote(url, agent_id="example-agent", default_scope="repo:demo")
            res = rem.add("Always keep API latency below 50 ms on prod routes.", turn_id="rt1")
            mem_id = next(a.mem_id for a in res.actions if a.mem_id)

            node = rem.get(mem_id)
            assert node is not None and "50 ms" in node.pi
            print("Remote get:", node.id, node.confidence)

            print("Remote explain eligible:", rem.explain("What is our API latency rule?")["eligible_count"])
            print("Remote timetravel count:", len(rem.timetravel(1.0)))

            snap = rem.export_data(scope="repo:demo")
            print("Remote export nodes:", len(snap["nodes"]))

            rem.handoff_save(
                task="Latency check",
                summary="Verified p95 budget under 50 ms",
                next_steps=["Ship v0.6.0"],
            )
            pkt = rem.handoff_resume(next_agent="claude-code")
            print("Handoff ready:", "Latency check" in pkt["prompt"])

            assert rem.delete(mem_id) is True
            print("Remote delete verified.")
        finally:
            server.shutdown()
            server.server_close()
            runtime.close()


if __name__ == "__main__":
    main()
