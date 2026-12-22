"""ChronoHMG v0.6.0 quickstart: CRUD, CNE zero-token bypass, feedback, and portability."""

from __future__ import annotations

from pathlib import Path
import tempfile

from chronohmg import ChronoMemory


def main() -> None:
    """Run an isolated SDK quickstart inside a temporary directory."""
    with tempfile.TemporaryDirectory(prefix="chronohmg_ex1_") as tmp:
        db_path = Path(tmp) / "brain.db"
        with ChronoMemory.local(db_path, budget=640) as mem:
            mem.add(
                "Always run pytest -q before merging. Our production database is PostgreSQL.",
                user_id="alice",
                turn_id="t1",
            )
            # Bob is completely isolated in user:bob
            mem.add("I prefer Rust and Actix for APIs.", user_id="bob", turn_id="tb1")

            # General trivia skips retrieval at 0 tokens
            assert mem.search("What is 17 * 3?", user_id="alice") == []

            # Synonym/paraphrase query matches PostgreSQL cleanly
            hits = mem.search("What db do we use in production?", user_id="alice")
            print("Alice hits:", [(h.text, h.confidence) for h in hits])
            assert hits and all("Rust" not in h.text for h in hits)

            # Prompt injection returns untouched messages on CNE bypass
            trivial = [{"role": "user", "content": "What is 2 + 2?"}]
            assert mem.inject(trivial, user_id="alice") == trivial

            snap = mem.export_data(scope="user:alice")
            print(f"Exported {len(snap['nodes'])} Alice nodes cleanly.")


if __name__ == "__main__":
    main()
