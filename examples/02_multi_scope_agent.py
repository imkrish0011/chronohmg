"""Multi-scope coding-agent memory sharing global rules with zero cross-repo leakage."""

from chronohmg import MemoryOS


def main() -> None:
    with MemoryOS(db_path=":memory:", budget=480) as mem:
        mem.ingest("Prefer concise Python typing.", turn_id="g1", scope="global")
        mem.ingest("Database is PostgreSQL 16.", turn_id="a1", scope="repo:alpha")
        mem.ingest("Database is SQLite WAL.", turn_id="b1", scope="repo:beta")

        for repo in ("repo:alpha", "repo:beta"):
            res = mem.recall("What database and typing style should I use?", scope=repo)
            print(f"\n--- {repo} ({res.tokens_used}/{res.budget} tok) ---")
            print(res.context)


if __name__ == "__main__":
    main()
