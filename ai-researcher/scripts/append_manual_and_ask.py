"""Step 2+ Script: Append a New Manual Folder to the Existing Graph & Ask Questions.

This script is designed for ADDING (appending) a 2nd, 3rd, or Nth manual folder
to your existing FalkorDB knowledge graph:
  - NEVER resets or wipes your vector/graph database or past agent experiences.
  - Automatically skips any chunks that were already ingested previously.
  - Appends only the new folder's chunks into FalkorDB with live [1/N] progress.
  - Immediately opens Q&A so you can ask questions about the newly added manual
    (while retaining all knowledge and memories from earlier manuals).

Usage:
    # Interactive mode (shows folder status table, lets you pick the next folder to append, then opens Q&A):
    uv run python scripts/append_manual_and_ask.py

    # Or pass the next folder to append directly:
    uv run python scripts/append_manual_and_ask.py data/Imagekit-Plugin

    # Or append a folder and immediately run a test question across all 3 interfaces:
    uv run python scripts/append_manual_and_ask.py data/turso-database/agent-guides --mode all -q "How does Turso handle MVCC?"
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
    list_data_folders,
    out,
    resolve_folder_path,
    run_mcp_query,
    run_terminal_query,
    run_web_query,
)


async def pick_next_folder_interactively() -> Path:
    data_root = PROJECT_ROOT / "data"
    subfolders = sorted([d for d in data_root.iterdir() if d.is_dir()])
    if not subfolders:
        return data_root

    await list_data_folders()
    out("Select a manual folder to APPEND to your existing knowledge graph:")
    for idx, folder in enumerate(subfolders, start=1):
        out(f"  [{idx}] {folder.name}")
    sys.__stdout__.write("\nEnter folder number, folder name, or relative path (e.g. data/turso-database/agent-guides) > ")
    sys.__stdout__.flush()
    choice = sys.stdin.readline().strip()
    if not choice:
        sys.exit(0)
    if choice.isdigit():
        i = int(choice) - 1
        if 0 <= i < len(subfolders):
            return subfolders[i]
    return resolve_folder_path(choice)


async def main():
    parser = argparse.ArgumentParser(
        description="Append a new manual folder into FalkorDB (preserving all existing data & memories) and ask questions."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Manual folder or subfolder inside data/ to append (e.g. data/Imagekit-Plugin or data/turso-database). Omit to pick interactively.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Only list all folders in data/ and how many chunks are already in FalkorDB.",
    )
    parser.add_argument(
        "--mode",
        choices=["terminal", "mcp", "web", "all"],
        default="terminal",
        help="Interface to use for asking questions after appending (default: terminal).",
    )
    parser.add_argument(
        "-q",
        "--question",
        default=None,
        help="Optional single question to ask right after appending. Omit for interactive Q&A loop.",
    )
    args = parser.parse_args()

    if args.list:
        await list_data_folders()
        return

    target_dir = (
        resolve_folder_path(args.folder)
        if args.folder
        else await pick_next_folder_interactively()
    )
    if not target_dir.exists():
        out(f"Error: Folder not found: {target_dir}")
        sys.exit(1)

    out("\n" + "=" * 74)
    out(" APPEND MODE: Adding New Manual Folder to Existing Knowledge Graph")
    out(" (All previously ingested manuals and past experiences are preserved)")
    out(f" Target Folder: {target_dir}")
    out("=" * 74)

    from app.ingestion import IngestionPipeline
    from app.graph_store import _store

    pipeline = IngestionPipeline(data_dir=str(target_dir))
    await pipeline.process_all()

    out("\n" + "=" * 74)
    out(f" Finished appending {target_dir.name}! Ready for your questions.")
    out("=" * 74)

    if args.question:
        q = args.question
        if args.mode in ("terminal", "all"):
            out("\n[1/3 — TERMINAL CLI]")
            ans_term = await run_terminal_query(q, record_memory=True)
            out(f"\n{ans_term}\n")
        if args.mode in ("mcp", "all"):
            out("\n[2/3 — MCP SERVER (stdio)]")
            ans_mcp = await run_mcp_query(q)
            out(f"\n{ans_mcp}\n")
        if args.mode in ("web", "all"):
            out("\n[3/3 — ADK WEB FASTAPI]")
            apps_list, ans_web = await run_web_query(q)
            out(f"Apps: {apps_list}\n\n{ans_web}\n")
    else:
        await interactive_loop(args.mode)

    if _store is not None:
        await _store.close()


if __name__ == "__main__":
    asyncio.run(main())

