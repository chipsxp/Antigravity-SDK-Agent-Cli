"""End-to-end smoke test for the local Graphiti stack (graph DB + Ollama/LM Studio + reranker).

Ingests two tiny episodes, then searches for them. Entirely local; adds a handful
of nodes tagged with 'smoke_test' episode names to whichever GRAPH_BACKEND is active.

    uv run python scripts/smoke_test_graph.py
"""
import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    __print(*args, **kwargs)

import asyncio
import datetime
from datetime import timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from graphiti_core.nodes import EpisodeType

from app.graph_store import get_store

EPISODES = [
    ("smoke_test_1", "FalkorDB is a graph database that Graphiti can use as a storage backend."),
    ("smoke_test_2", "Graphiti builds a temporal knowledge graph from episodes using a local LLM."),
]


async def main():
    store = get_store()
    await store.setup_schema()

    for name, body in EPISODES:
        __print(f"Ingesting {name} ...")
        await store.client.add_episode(
            name=name,
            episode_body=body,
            source=EpisodeType.text,
            reference_time=datetime.datetime.now(timezone.utc),
            source_description="smoke test",
        )

    __print("\nSearching: 'Which database does Graphiti use for storage?'")
    results = await store.search("Which database does Graphiti use for storage?", num_results=5)
    for r in results:
        __print(f"  - {getattr(r, 'fact', r)}")

    await store.close()
    if not results:
        __print("\nFAIL: search returned nothing.")
        raise SystemExit(1)
    __print(f"\nOK: {len(results)} fact(s) retrieved from {store.describe()}.")


if __name__ == "__main__":
    asyncio.run(main())
