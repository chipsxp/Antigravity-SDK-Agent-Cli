"""Step 1 Script: Start Your First Manual Ingestion in a Domain Library & Ask Questions.

Usage:
    # List all domains (web-cms, adk-cli, 3d-modeling) and manuals:
    uv run python scripts/first_ingest_and_ask.py --list

    # Ingest a manual into its domain (domain is auto-detected from path or set via -d):
    uv run python scripts/first_ingest_and_ask.py data/web-cms/Paypal-SDK-REST-API

    # Or specify --domain explicitly:
    uv run python scripts/first_ingest_and_ask.py -d adk-cli my-first-adk-manual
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


async def pick_folder_interactively(domain: Optional[str] = None) -> Tuple[str, Path]:
    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    dom_dir = get_domain_dir(eff_domain, get_data_root())
    await list_data_folders(domain=domain)

    subfolders = (
        sorted([d for d in dom_dir.iterdir() if d.is_dir() and not d.name.startswith(".")])
        if dom_dir.exists()
        else []
    )
    if subfolders:
        out(f"Available manual folders in domain '{eff_domain}':")
        for idx, folder in enumerate(subfolders, start=1):
            out(f"  [{idx}] {folder.name}")
    sys.__stdout__.write(
        f"\nEnter manual number, name, or path (default domain: {eff_domain}) > "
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
        description="First-time domain manual ingestion + Q&A verification script."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Manual folder inside data/<domain>/ to ingest (e.g. data/web-cms/Paypal-SDK-REST-API).",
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
        help="List all domains, manual subfolders, and chunk/memory counts.",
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
        help="Optional single question to ask right after ingestion.",
    )
    parser.add_argument(
        "--project-path",
        default=None,
        help="Optional ongoing project folder for E2E test inspection and report output.",
    )
    parser.add_argument(
        "--save-report",
        default=None,
        help="Optional Markdown report filename/path inside --project-path.",
    )
    args = parser.parse_args()

    try:
        if args.list:
            await list_data_folders(domain=args.domain)
            return

        resolved_domain, target_dir = (
            resolve_folder_path(args.folder, args.domain)
            if args.folder
            else await pick_folder_interactively(args.domain)
        )
        if not target_dir.exists():
            out(f"Error: Folder not found: {target_dir}")
            sys.exit(1)

        out("\n" + "=" * 74)
        out(f" FIRST MANUAL INGESTION -> Domain '{resolved_domain}'")
        out(f" Target Folder: {target_dir}")
        out("=" * 74)

        from app.ingestion import IngestionPipeline

        pipeline = IngestionPipeline(data_dir=str(target_dir), domain=resolved_domain)
        await pipeline.process_all()

        out("\n" + "=" * 74)
        out(f" '{target_dir.name}' is ready in isolated domain '{resolved_domain}'!")
        out("=" * 74)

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
