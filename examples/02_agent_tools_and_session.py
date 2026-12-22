"""ChronoHMG v0.6.0 example: MemGPT-style self-editing tools and stateful MemorySession."""

from __future__ import annotations

import json

from chronohmg import ChronoMemory, build_tool_schemas


def main() -> None:
    """Demonstrate OpenAI/Anthropic tool schemas, safe tool dispatch, and MemorySession."""
    openai_tools = build_tool_schemas("openai")
    anthropic_tools = build_tool_schemas("anthropic")
    print(f"Loaded {len(openai_tools)} OpenAI tools and {len(anthropic_tools)} Anthropic tools.")

    with ChronoMemory(budget=512) as mem:
        save_out = mem.execute_tool(
            "memory_save",
            json.dumps({"text": "Always use ruff format and strict typing in CI."}),
            user_id="dev",
        )
        assert save_out["ok"] is True

        search_out = mem.execute_tool("memory_search", {"query": "Which formatter do we use?"}, user_id="dev")
        print("Tool search:", search_out["count"], "hit(s)")

        # Stateful session wrapper injects relevant memory automatically
        def fake_llm(messages: list[dict[str, str]]) -> str:
            has_sys = any(m["role"] == "system" and "TypeScript" in m["content"] for m in messages)
            return f"context_present={has_sys}"

        session = mem.session(user_id="dev", session_id="demo")
        session.run("I prefer TypeScript strict mode for frontend apps.", fake_llm)
        reply = session.run("What frontend mode do I prefer?", fake_llm)
        print("Session reply:", reply)
        assert reply == "context_present=True"


if __name__ == "__main__":
    main()
