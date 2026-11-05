"""Step 1 Script: Start Your Very First Manual Ingestion & Ask Questions.

This script is designed for a user's FIRST manual ingestion:
  1. Ensures the FalkorDB / Graphiti schema indices are initialized.
  2. Ingests your chosen first manual folder from `data/` (with live [1/N] progress).
  3. Immediately lets you ask questions about that manual (via Terminal, MCP Server,
     ADK Web API, or all 3 interfaces) and saves your Q&A into episodic memory.

Usage:
    # Interactive mode (lists folders in data/, lets you pick your first folder, then opens Q&A):
    uv run python scripts/first_ingest_and_ask.py

    # Or pass your first folder directly:
    uv run python scripts/first_ingest_and_ask.py data/Paypal-SDK-REST-API

    # Or pass a folder + an immediate test question + interface mode (terminal, mcp, web, all):
    uv run python scripts/first_ingest_and_ask.py data/Paypal-SDK-REST-API --mode all -q "What PayPal components handle card entry?"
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


async def pick_folder_interactively() -> Path:
    data_root = PROJECT_ROOT / "data"
    subfolders = sorted([d for d in data_root.iterdir() if d.is_dir()])
    if not subfolders:
        return data_root

    await list_data_folders()
    out("Available folders in data/:")
    for idx, folder in enumerate(subfolders, start=1):
        out(f"  [{idx}] {folder.name}")
    sys.__stdout__.write("\nEnter the number or name of the FIRST folder to ingest > ")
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
        description="First-time manual ingestion + Q&A verification script."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="First subfolder inside data/ to ingest (e.g. data/Paypal-SDK-REST-API). Omit to choose interactively.",
    )
    parser.add_argument(
        "--mode",
        choices=["terminal", "mcp", "web", "all"],
        default="terminal",
        help="Interface to use for asking questions after ingestion (default: terminal).",
    )
    parser.add_argument(
        "-q",
        "--question",
        default=None,
        help="Optional single question to ask right after ingestion. Omit for interactive Q&A loop.",
    )
    args = parser.parse_args()

    target_dir = (
        resolve_folder_path(args.folder)
        if args.folder
        else await pick_folder_interactively()
    )
    if not target_dir.exists():
        out(f"Error: Folder not found: {target_dir}")
        sys.exit(1)

    out("\n" + "=" * 74)
    out(" FIRST MANUAL INGESTION: Initializing Schema & Ingesting First Folder")
    out(f" Target Folder: {target_dir}")
    out("=" * 74)

    from app.ingestion import IngestionPipeline
    from app.graph_store import _store

    pipeline = IngestionPipeline(data_dir=str(target_dir))
    await pipeline.process_all()

    out("\n" + "=" * 74)
    out(f" First manual folder ({target_dir.name}) is ready in FalkorDB!")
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

