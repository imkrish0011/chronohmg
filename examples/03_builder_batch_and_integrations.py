"""ChronoHMG v0.6.0 example: MemoryBuilder, add_many, and zero-dep framework adapters."""

from __future__ import annotations

import asyncio

from chronohmg import (
    LangChainMemoryAdapter,
    LlamaIndexMemoryAdapter,
    MemoryBuilder,
    make_fastapi_dependency,
    remember_turns,
)


def main() -> None:
    """Showcase fluent builder, batch ingestion, and duck-typed framework helpers."""
    with (
        MemoryBuilder()
        .in_memory()
        .budget(512)
        .scope("repo:billing")
        .strict_scope(True)
        .vector_pack("int8")
        .build()
    ) as mem:
        # Batch ingestion across mixed formats
        results = mem.add_many(
            [
                "Always run pytest -q for billing tests.",
                {"text": "Billing deploys run on Vercel.", "source_tier": "explicit"},
                ("I relocated to Pune last week.", {"scope": "personal", "turn_id": "t_city"}),
            ]
        )
        print(f"Batch ingested {len(results)} entries.")

        # Duck-typed LangChain adapter
        lc = LangChainMemoryAdapter(mem, scope="repo:billing")
        lc.save_context({"input": "Our database is PostgreSQL."}, {"output": "Noted."})
        vars_out = lc.load_memory_variables({"input": "What db do we use?"})
        print("LangChain context loaded:", bool(vars_out["history"]))

        # Duck-typed LlamaIndex adapter
        li = LlamaIndexMemoryAdapter(mem, scope="repo:billing")
        print("LlamaIndex facts:", len(li.get_all()))

        # FastAPI dependency generator
        get_mem = make_fastapi_dependency(mem)
        dep_gen = get_mem()
        assert next(dep_gen) is mem
        dep_gen.close()

        # Sync + async @remember_turns decorator
        @remember_turns(mem, scope="repo:billing", query_arg="prompt", inject_kwarg="ctx")
        def sync_agent(prompt: str, ctx: str = "") -> str:
            return f"ctx_chars={len(ctx)}"

        @remember_turns(mem, scope="repo:billing", query_arg="prompt", inject_kwarg="ctx")
        async def async_agent(prompt: str, ctx: str = "") -> str:
            return f"async_ctx_chars={len(ctx)}"

        print(sync_agent("Where is billing deployed?"))
        print(asyncio.run(async_agent("What test command do we use?")))


if __name__ == "__main__":
    main()
