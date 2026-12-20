"""Template for wiring local Ollama, Groq, or Gemini (OpenAI-compat) into ChronoHMG.

Run only when an OpenAI-compatible server is running (e.g., Ollama on 127.0.0.1:11434)
and optionally after `pip install "chronohmg[embed]"`.
"""

import os

from chronohmg import MemoryOS
from chronohmg.adapters import (
    OpenAICompatClient,
    OpenAICompatConflictJudge,
    OpenAICompatExtractor,
)


def main() -> None:
    client = OpenAICompatClient(
        base_url=os.environ.get("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        api_key=os.environ.get("LLM_API_KEY", "ollama"),
        model=os.environ.get("LLM_MODEL", "qwen2.5:3b"),
    )
    with MemoryOS(
        db_path=":memory:",
        extractor=OpenAICompatExtractor(client),
        conflict_judge=OpenAICompatConflictJudge(client),
    ) as mem:
        mem.ingest("The Delhi office commute was rough.", turn_id="t1", scope="personal")
        print(mem.recall("Which city do I commute in?", scope="personal").context)


if __name__ == "__main__":
    main()
