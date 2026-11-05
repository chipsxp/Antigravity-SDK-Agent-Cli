"""Ask the AI Researcher Questions Anytime (Without Running Ingestion).

Supports querying your existing FalkorDB knowledge graph and episodic memory via:
  - --mode terminal (default): Direct ADK InMemoryRunner in the terminal
  - --mode mcp               : Spawns app.mcp_server over MCP stdio
  - --mode web               : Queries the ADK Web FastAPI server (/list-apps + /run)
  - --mode all               : Runs your question through ALL 3 interfaces

Every question and answer is automatically saved as a past experience in Graphiti memory.

Usage:
    # 1. Interactive Q&A loop in the terminal:
    uv run python scripts/ask.py

    # 2. One-shot question in the terminal:
    uv run python scripts/ask.py "How do I configure the ImageKit plugin in Strapi?"

    # 3. Test a question across all 3 interfaces (Terminal, MCP Server, ADK Web):
    uv run python scripts/ask.py --mode all "What PayPal components handle card entry?"
"""
import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from scripts.ingest_and_ask import (
    interactive_loop,
    out,
    run_mcp_query,
    run_terminal_query,
    run_web_query,
)


async def main():
    parser = argparse.ArgumentParser(
        description="Ask the AI Researcher questions anytime (one-shot or interactive loop)."
    )
    parser.add_argument(
        "question",
        nargs="*",
        help="Optional question to ask directly. Omit to enter the interactive Q&A loop.",
    )
    parser.add_argument(
        "--mode",
        choices=["terminal", "mcp", "web", "all"],
        default="terminal",
        help="Interface to query: terminal (default), mcp, web, or all.",
    )
    args = parser.parse_args()

    query = " ".join(args.question).strip() if args.question else ""

    if query:
        if args.mode in ("terminal", "all"):
            out("\n" + "=" * 72)
            out(" [TERMINAL CLI (InMemoryRunner)]")
            out(f" Question: {query}")
            out("=" * 72)
            ans_term = await run_terminal_query(query, record_memory=True)
            out(f"\nAnswer:\n{ans_term}\n")

        if args.mode in ("mcp", "all"):
            out("\n" + "=" * 72)
            out(" [MCP SERVER (stdio -> app.mcp_server -> ask_researcher)]")
            out(f" Question: {query}")
            out("=" * 72)
            ans_mcp = await run_mcp_query(query)
            out(f"\nMCP Server Answer:\n{ans_mcp}\n")

        if args.mode in ("web", "all"):
            out("\n" + "=" * 72)
            out(" [ADK WEB FASTAPI SERVER (/list-apps + /run)]")
            out(f" Question: {query}")
            out("=" * 72)
            apps_list, ans_web = await run_web_query(query)
            out(f"Registered ADK Web Apps: {apps_list}")
            out(f"\nADK Web Answer:\n{ans_web}\n")
    else:
        await interactive_loop(args.mode)

    from app.graph_store import _store

    if _store is not None:
        await _store.close()


if __name__ == "__main__":
    asyncio.run(main())
