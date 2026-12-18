"""Step 2+ Script: Append a New Manual Folder Into an Isolated Domain Library & Ask Questions.

Usage:
    # List all domains (web-cms, adk-cli, 3d-modeling) and their ingested manuals/memories:
    uv run python scripts/append_manual_and_ask.py --list

    # Append a manual into web-cms (auto-detected from path):
    uv run python scripts/append_manual_and_ask.py data/web-cms/turso-database/agent-guides

    # Append a manual into adk-cli or 3d-modeling:
    uv run python scripts/append_manual_and_ask.py -d adk-cli data/adk-cli/adk-docs
"""
import argparse
import asyncio
import sys
from pathlib import Path
from typing import Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from app.domains import DEFAULT_DOMAIN, get_data_root, get_domain_dir, match_domain_folder_name
from scripts.ingest_and_ask import (
    interactive_loop,
    list_data_folders,
    out,
    resolve_folder_path,
    run_mcp_query,
    run_terminal_query,
    run_web_query,
)


async def pick_next_folder_interactively(domain: Optional[str] = None) -> Tuple[str, Path]:
    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    dom_dir = get_domain_dir(eff_domain, get_data_root())
    await list_data_folders(domain=domain)

    subfolders = (
        sorted([d for d in dom_dir.iterdir() if d.is_dir() and not d.name.startswith(".")])
        if dom_dir.exists()
        else []
    )
    if subfolders:
        out(f"Select a manual folder to APPEND into domain '{eff_domain}':")
        for idx, folder in enumerate(subfolders, start=1):
            out(f"  [{idx}] {folder.name}")
    sys.__stdout__.write(
        f"\nEnter folder number, name, or path (e.g. data/{eff_domain}/turso-database/agent-guides) > "
    )
    sys.__stdout__.flush()
    choice = sys.stdin.readline().strip()
    if not choice:
        sys.exit(0)
    if choice.isdigit() and subfolders:
        i = int(choice) - 1
        if 0 <= i < len(subfolders):
            return eff_domain, subfolders[i]
    return resolve_folder_path(choice, explicit_domain=domain)


async def main():
    parser = argparse.ArgumentParser(
        description="Append a manual folder into an isolated domain graph (preserving existing data & memories)."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Manual folder inside data/<domain>/ to append (omit to pick interactively).",
    )
    parser.add_argument(
        "-d",
        "--domain",
        default=None,
        help=f"Domain library (e.g. web-cms, adk-cli, 3d-modeling; default: {DEFAULT_DOMAIN}).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all domain libraries, manual folders, chunk progress, and memory counts.",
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
        help="Optional single question to ask right after appending.",
    )
    parser.add_argument(
        "--project-path",
        default=None,
        help="Optional ongoing project folder for E2E logs and report writing.",
    )
    parser.add_argument(
        "--save-report",
        default=None,
        help="Optional Markdown report filename/path inside --project-path.",
    )
    parser.add_argument(
        "--ingest-only",
        action="store_true",
        help="Exit immediately after ingestion (and unloading qwen3.5:4b) without opening interactive Q&A.",
    )
    args = parser.parse_args()

    try:
        if args.list:
            await list_data_folders(domain=args.domain)
            return

        resolved_domain, target_dir = (
            resolve_folder_path(args.folder, args.domain)
            if args.folder
            else await pick_next_folder_interactively(args.domain)
        )
        if not target_dir.exists():
            out(f"Error: Folder not found: {target_dir}")
            sys.exit(1)

        out("\n" + "=" * 74)
        out(f" APPEND MODE: Adding Manual Folder to Isolated Domain '{resolved_domain}'")
        out(" (All previously ingested manuals and domain memories are preserved)")
        out(f" Target Folder: {target_dir}")
        out("=" * 74)

        from app.ingestion import IngestionPipeline

        pipeline = IngestionPipeline(data_dir=str(target_dir), domain=resolved_domain)
        await pipeline.process_all()

        out("\n" + "=" * 74)
        out(f" Finished appending '{target_dir.name}' into domain '{resolved_domain}'!")
        out("=" * 74)

        if args.ingest_only and not args.question:
            return

        if args.question:
            q = args.question
            if args.mode in ("terminal", "all"):
                out(f"\n[1/3 — TERMINAL CLI | domain={resolved_domain}]")
                ans_term = await run_terminal_query(
                    q,
                    domain=resolved_domain,
                    project_path=args.project_path,
                    save_report_path=args.save_report,
                    record_memory=True,
                )
                out(f"\n{ans_term}\n")
            if args.mode in ("mcp", "all"):
                out(f"\n[2/3 — MCP SERVER (stdio) | domain={resolved_domain}]")
                ans_mcp = await run_mcp_query(
                    q, domain=resolved_domain, project_path=args.project_path
                )
                out(f"\n{ans_mcp}\n")
            if args.mode in ("web", "all"):
                out(f"\n[3/3 — ADK WEB FASTAPI | domain={resolved_domain}]")
                apps_list, ans_web = await run_web_query(
                    q, domain=resolved_domain, project_path=args.project_path
                )
                out(f"Apps: {apps_list}\n\n{ans_web}\n")
        else:
            await interactive_loop(
                args.mode, domain=resolved_domain, project_path=args.project_path
            )
    finally:
        from app.graph_store import _store

        if _store is not None:
            await _store.close()


if __name__ == "__main__":
    asyncio.run(main())
