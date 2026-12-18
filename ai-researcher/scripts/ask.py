"""Ask the AI Researcher Questions Anytime Scoped to a Domain Library.

Usage:
    # 1. Interactive Q&A loop in default domain (web-cms):
    uv run python scripts/ask.py

    # 2. Interactive or one-shot Q&A in a specific domain (adk-cli, 3d-modeling, web-cms):
    uv run python scripts/ask.py -d web-cms -q "How do I configure the ImageKit plugin in Strapi?"

    # 3. Inspect recorded E2E bugs, root-cause theories, and YES/NO fixes in a domain:
    uv run python scripts/ask.py -d web-cms --memories

    # 4. Test a question across all 3 interfaces (Terminal, MCP Server, ADK Web):
    uv run python scripts/ask.py -d web-cms --mode all -q "What manuals are ingested in web-cms?"
"""
import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from app.domains import DEFAULT_DOMAIN, match_domain_folder_name
from scripts.ingest_and_ask import (
    interactive_loop,
    list_data_folders,
    out,
    run_mcp_query,
    run_terminal_query,
    run_web_query,
    show_domain_memories,
)


async def main():
    parser = argparse.ArgumentParser(
        description="Ask the AI Researcher questions scoped to an isolated domain library."
    )
    parser.add_argument(
        "positional_question",
        nargs="*",
        help="Optional question to ask directly.",
    )
    parser.add_argument(
        "-q",
        "--question",
        default=None,
        help="Question to ask directly (alternative to positional question).",
    )
    parser.add_argument(
        "-d",
        "--domain",
        default=None,
        help=f"Domain library to query (e.g. web-cms, adk-cli, 3d-modeling; default: {DEFAULT_DOMAIN}).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all domains, manuals, and isolated memory counts.",
    )
    parser.add_argument(
        "--memories",
        action="store_true",
        help="List recorded engineering/E2E experiences in the target domain.",
    )
    parser.add_argument(
        "--mode",
        choices=["terminal", "mcp", "web", "all"],
        default="terminal",
        help="Interface to query: terminal (default), mcp, web, or all.",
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
    parser.add_argument(
        "--launch-web",
        action="store_true",
        help="Launch `uv run adk web` browser server on http://127.0.0.1:8000.",
    )
    args = parser.parse_args()

    try:
        if args.list:
            await list_data_folders(domain=args.domain)
            return

        if args.memories:
            await show_domain_memories(domain=args.domain)
            return

        if args.launch_web:
            out("\nLaunching ADK Web UI at http://127.0.0.1:8000 (Ctrl+C to stop)...")
            subprocess.run(["uv", "run", "adk", "web"], cwd=str(PROJECT_ROOT), check=False)
            return

        eff_domain = match_domain_folder_name(args.domain or DEFAULT_DOMAIN)
        query = (args.question or " ".join(args.positional_question or [])).strip()

        if query:
            ans_term = ans_mcp = ans_web = ""
            apps_list = []

            if args.mode in ("terminal", "all"):
                out("\n" + "=" * 72)
                out(f" [TERMINAL CLI (InMemoryRunner) | domain={eff_domain}]")
                out(f" Question: {query}")
                out("=" * 72)
                ans_term = await run_terminal_query(
                    query,
                    domain=eff_domain,
                    project_path=args.project_path,
                    save_report_path=args.save_report,
                    record_memory=True,
                )
                out(f"\nAnswer:\n{ans_term}\n")

            if args.mode in ("mcp", "all"):
                out("\n" + "=" * 72)
                out(f" [MCP SERVER (stdio -> app.mcp_server -> ask_researcher) | domain={eff_domain}]")
                out(f" Question: {query}")
                out("=" * 72)
                ans_mcp = await run_mcp_query(
                    query,
                    domain=eff_domain,
                    project_path=args.project_path,
                    save_report_path=args.save_report if args.mode == "mcp" else None,
                )
                out(f"\nMCP Server Answer:\n{ans_mcp}\n")

            if args.mode in ("web", "all"):
                out("\n" + "=" * 72)
                out(f" [ADK WEB FASTAPI SERVER (/list-apps + /run) | domain={eff_domain}]")
                out(f" Question: {query}")
                out("=" * 72)
                apps_list, ans_web = await run_web_query(
                    query, domain=eff_domain, project_path=args.project_path
                )
                out(f"Registered ADK Web Apps: {apps_list}")
                out(f"\nADK Web Answer:\n{ans_web}\n")

            if args.mode == "all":
                out("=" * 72)
                out(f" ALL 3 INTERFACES SUMMARY (domain={eff_domain})")
                out("=" * 72)
                out(f"  1. Terminal CLI : {'PASS' if ans_term else 'EMPTY'} ({len(ans_term)} chars)")
                out(f"  2. MCP Server   : {'PASS' if ans_mcp else 'EMPTY'} ({len(ans_mcp)} chars)")
                out(f"  3. ADK Web API  : {'PASS' if ans_web else 'EMPTY'} ({len(ans_web)} chars, apps={apps_list})")
                out("=" * 72)
        else:
            await interactive_loop(
                args.mode, domain=eff_domain, project_path=args.project_path
            )
    finally:
        from app.graph_store import _store

        if _store is not None:
            await _store.close()


if __name__ == "__main__":
    asyncio.run(main())
