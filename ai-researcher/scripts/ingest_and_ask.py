"""Domain-Isolated Folder Ingestion & Multi-Interface Verification Engine.

Appends manuals one folder at a time into a domain's isolated FalkorDB graph
(e.g. `web-cms`, `adk-cli`, `3d-modeling`) without touching other domains or
resetting past experiences, and tests questions across all 3 interfaces:
  1. --mode terminal : Direct ADK InMemoryRunner CLI
  2. --mode mcp      : Real MCP stdio client -> app.mcp_server
  3. --mode web      : ADK FastAPI web server (/list-apps + /run)
  4. --mode all      : Runs across ALL 3 interfaces and prints a summary
"""
import argparse
import asyncio
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from app.domains import (
    DEFAULT_DOMAIN,
    active_domain_var,
    active_project_var,
    match_domain_folder_name,
    resolve_domain_and_path,
    turn_recorded_var,
)
from app.project_context import format_domain_inventory_table, write_markdown_report


def out(msg: str = ""):
    sys.__stdout__.write(msg + "\n")
    sys.__stdout__.flush()


def resolve_folder_path(
    folder_arg: Optional[str],
    explicit_domain: Optional[str] = None,
) -> Tuple[str, Path]:
    return resolve_domain_and_path(target=folder_arg, explicit_domain=explicit_domain)


async def list_data_folders(domain: Optional[str] = None):
    from app.graph_store import get_store

    store = get_store()
    inventory = await store.get_domain_inventory(domain=domain)
    out("\n" + format_domain_inventory_table(inventory, detailed=True) + "\n")


async def show_domain_memories(domain: Optional[str] = None, limit: int = 15):
    from app.memory import ZepMemoryStore

    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    mem = ZepMemoryStore()
    items = await mem.list_memories_async(domain=eff_domain, limit=limit)
    out("\n" + "=" * 78)
    out(f" Isolated Engineering Experiences for Domain: {eff_domain} ({len(items)} shown)")
    out("=" * 78)
    if not items:
        out("  (No experiences recorded yet in this domain.)")
    for idx, item in enumerate(items, start=1):
        out(f"\n[{idx}] {item['name']}  ({item.get('created_at', '')})")
        out(f"    Source: {item.get('source_description', '')}")
        for line in (item.get("content") or "").splitlines():
            out(f"    {line}")
    out("=" * 78 + "\n")


async def run_terminal_query(
    query: str,
    domain: Optional[str] = None,
    project_path: Optional[str] = None,
    save_report_path: Optional[str] = None,
    record_memory: bool = True,
) -> str:
    """Mode 1: Run query via ADK InMemoryRunner scoped to `domain`."""
    from google.adk.runners import InMemoryRunner
    from app.agent import app, memory_store

    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    eff_project = (project_path or "").strip()

    dom_token = active_domain_var.set(eff_domain)
    proj_token = active_project_var.set(eff_project)
    rec_token = turn_recorded_var.set(False)

    try:
        prompt_parts = [f"[Active Domain Library: {eff_domain}]"]
        if eff_project:
            prompt_parts.append(
                f"[Active Ongoing Project Folder: {eff_project} — use `read_project_e2e_context` if E2E/project files are relevant]"
            )
        prompt_parts.append(query)

        runner = InMemoryRunner(app=app)
        events = await runner.run_debug("\n".join(prompt_parts), quiet=True)
        response_text = ""

        for event in events:
            if getattr(event, "content", None) and hasattr(event.content, "parts") and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "function_call", None):
                        if getattr(part.function_call, "name", "") == "record_solution_outcome":
                            turn_recorded_var.set(True)
                    if hasattr(part, "text") and part.text:
                        response_text += part.text

        answer = response_text.strip()
        if save_report_path and eff_project and answer:
            saved = write_markdown_report(Path(eff_project), save_report_path, answer)
            answer += f"\n\n---\n*Saved report to `{saved}`*"

        if record_memory and answer and not turn_recorded_var.get() and memory_store:
            await memory_store.record_engineering_experience(
                problem_or_bug=query,
                code_edits_or_solution=answer[:800],
                fixed="yes",
                event_type="research_qa",
                domain=eff_domain,
                project_name=eff_project or None,
            )
        return answer
    finally:
        active_domain_var.reset(dom_token)
        active_project_var.reset(proj_token)
        turn_recorded_var.reset(rec_token)


async def run_mcp_query(
    query: str,
    domain: Optional[str] = None,
    project_path: Optional[str] = None,
    save_report_path: Optional[str] = None,
) -> str:
    """Mode 2: Spawn app.mcp_server over MCP stdio and invoke `ask_researcher`."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    server_params = StdioServerParameters(
        command="uv",
        args=[
            "--directory",
            str(PROJECT_ROOT),
            "run",
            "--env-file",
            ".env",
            "python",
            "-m",
            "app.mcp_server",
        ],
    )
    tool_args = {"query": query, "domain": eff_domain}
    if project_path:
        tool_args["project_path"] = project_path
    if save_report_path:
        tool_args["save_report_path"] = save_report_path

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            tool_names = [t.name for t in tools_result.tools]
            if "ask_researcher" not in tool_names:
                raise RuntimeError(f"ask_researcher tool not found in MCP server tools: {tool_names}")
            result = await session.call_tool("ask_researcher", arguments=tool_args)
            texts = [
                getattr(item, "text", str(item))
                for item in (result.content or [])
            ]
            return "\n".join(texts).strip()


async def run_web_query(
    query: str,
    domain: Optional[str] = None,
    project_path: Optional[str] = None,
) -> Tuple[List[str], str]:
    """Mode 3: Test the Google ADK Web FastAPI application (/list-apps and /run) scoped to `domain`."""
    import httpx
    from google.adk.cli.fast_api import get_fast_api_app

    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    eff_project = (project_path or "").strip()

    dom_token = active_domain_var.set(eff_domain)
    proj_token = active_project_var.set(eff_project)
    try:
        fastapi_app = get_fast_api_app(agents_dir=str(PROJECT_ROOT), web=True)
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=300.0) as client:
            apps_resp = await client.get("/list-apps")
            apps_resp.raise_for_status()
            apps_list = apps_resp.json()

            sess_resp = await client.post(
                "/apps/app/users/test_user/sessions",
                json={},
            )
            sess_resp.raise_for_status()
            session_id = sess_resp.json()["id"]

            prompt_text = f"[Active Domain Library: {eff_domain}]\n{query}"
            run_resp = await client.post(
                "/run",
                json={
                    "appName": "app",
                    "userId": "test_user",
                    "sessionId": session_id,
                    "newMessage": {
                        "role": "user",
                        "parts": [{"text": prompt_text}],
                    },
                },
            )
            run_resp.raise_for_status()
            events = run_resp.json()
            texts = []
            for ev in events:
                content = ev.get("content") or {}
                for part in content.get("parts") or []:
                    if part.get("text"):
                        texts.append(part["text"])
            return apps_list, "".join(texts).strip()
    finally:
        active_domain_var.reset(dom_token)
        active_project_var.reset(proj_token)


async def interactive_loop(
    mode: str,
    domain: Optional[str] = None,
    project_path: Optional[str] = None,
):
    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    out("\n" + "=" * 72)
    out(
        f" AI Researcher Interactive Q&A "
        f"(domain={eff_domain} | mode={mode} | type 'exit' to quit)"
    )
    out("=" * 72)
    while True:
        sys.__stdout__.write(f"\n[{eff_domain}] Question > ")
        sys.__stdout__.flush()
        line = sys.stdin.readline()
        if not line:
            break
        q = line.strip()
        if not q or q.lower() in {"exit", "quit", "q"}:
            break
        out(f"\nThinking via {mode} interface (domain={eff_domain})...")
        if mode == "mcp":
            ans = await run_mcp_query(q, domain=eff_domain, project_path=project_path)
        elif mode == "web":
            _, ans = await run_web_query(q, domain=eff_domain, project_path=project_path)
        else:
            ans = await run_terminal_query(q, domain=eff_domain, project_path=project_path)
        out("\n" + "-" * 72)
        out(ans)
        out("-" * 72)


async def async_main():
    parser = argparse.ArgumentParser(
        description="Append manuals into an isolated domain graph and query across Terminal, MCP, and ADK Web."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Manual folder to ingest (e.g. data/web-cms/Imagekit-Plugin or adk-cli/my-manual).",
    )
    parser.add_argument(
        "-d",
        "--domain",
        default=None,
        help=f"Target domain library (e.g. web-cms, adk-cli, 3d-modeling; default: {DEFAULT_DOMAIN}).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List domain libraries, manual folders, chunk counts, and isolated memory counts.",
    )
    parser.add_argument(
        "--memories",
        action="store_true",
        help="List recorded engineering/E2E experiences in the target domain's memory graph.",
    )
    parser.add_argument(
        "--skip-ingest",
        action="store_true",
        help="Skip folder ingestion and go straight to testing questions.",
    )
    parser.add_argument(
        "--mode",
        choices=["terminal", "mcp", "web", "all"],
        default="terminal",
        help="Interface to test: terminal (CLI), mcp (stdio MCP server), web (ADK Web FastAPI), or all.",
    )
    parser.add_argument(
        "-q",
        "--question",
        default=None,
        help="Question to ask immediately after ingestion. Omit for interactive Q&A prompt.",
    )
    parser.add_argument(
        "--project-path",
        default=None,
        help="Optional external ongoing project folder for E2E logs and report writing.",
    )
    parser.add_argument(
        "--save-report",
        default=None,
        help="Optional relative Markdown path inside --project-path to save the answer report.",
    )
    parser.add_argument(
        "--launch-web",
        action="store_true",
        help="Launch `uv run adk web` browser server on http://localhost:8000.",
    )
    args = parser.parse_args()

    try:
        if args.list:
            await list_data_folders(domain=args.domain)
            return

        if args.memories:
            await show_domain_memories(domain=args.domain)
            return

        resolved_domain = match_domain_folder_name(args.domain or DEFAULT_DOMAIN)
        if not args.skip_ingest and args.folder:
            resolved_domain, target_dir = resolve_folder_path(args.folder, args.domain)
            if not target_dir.exists():
                out(f"Error: Folder not found: {target_dir}")
                sys.exit(1)
            out("\n" + "=" * 74)
            out(f" STEP 1: Additive Folder Ingestion -> Domain '{resolved_domain}'")
            out(f" Target Folder: {target_dir}")
            out(" (Isolated graph: other domains and past experiences remain untouched)")
            out("=" * 74)
            from app.ingestion import IngestionPipeline

            pipeline = IngestionPipeline(data_dir=str(target_dir), domain=resolved_domain)
            await pipeline.process_all()

        if args.launch_web:
            out("\nLaunching ADK Web UI at http://localhost:8000 (Ctrl+C to stop)...")
            subprocess.run(["uv", "run", "adk", "web"], cwd=str(PROJECT_ROOT), check=False)
            return

        if args.question:
            q = args.question
            ans_term = ans_mcp = ans_web = ""
            apps_list: List[str] = []

            if args.mode in ("terminal", "all"):
                out("\n" + "=" * 72)
                out(f" [TEST 1/3 — TERMINAL CLI | domain={resolved_domain}]")
                out(f" Question: {q}")
                out("=" * 72)
                ans_term = await run_terminal_query(
                    q,
                    domain=resolved_domain,
                    project_path=args.project_path,
                    save_report_path=args.save_report,
                    record_memory=True,
                )
                out(f"\nTerminal Answer:\n{ans_term}\n")

            if args.mode in ("mcp", "all"):
                out("\n" + "=" * 72)
                out(f" [TEST 2/3 — MCP SERVER (stdio) | domain={resolved_domain}]")
                out(f" Question: {q}")
                out("=" * 72)
                ans_mcp = await run_mcp_query(
                    q,
                    domain=resolved_domain,
                    project_path=args.project_path,
                    save_report_path=args.save_report if args.mode == "mcp" else None,
                )
                out(f"\nMCP Server Answer:\n{ans_mcp}\n")

            if args.mode in ("web", "all"):
                out("\n" + "=" * 72)
                out(f" [TEST 3/3 — ADK WEB FASTAPI SERVER | domain={resolved_domain}]")
                out(f" Question: {q}")
                out("=" * 72)
                apps_list, ans_web = await run_web_query(
                    q, domain=resolved_domain, project_path=args.project_path
                )
                out(f"Registered ADK Web Apps: {apps_list}")
                out(f"\nADK Web Answer:\n{ans_web}\n")

            if args.mode == "all":
                out("=" * 72)
                out(f" ALL 3 INTERFACES SUMMARY (domain={resolved_domain})")
                out("=" * 72)
                out(f"  1. Terminal CLI : {'PASS' if ans_term else 'EMPTY'} ({len(ans_term)} chars)")
                out(f"  2. MCP Server   : {'PASS' if ans_mcp else 'EMPTY'} ({len(ans_mcp)} chars)")
                out(f"  3. ADK Web API  : {'PASS' if ans_web else 'EMPTY'} ({len(ans_web)} chars, apps={apps_list})")
                out("=" * 72)
        else:
            await interactive_loop(
                args.mode, domain=resolved_domain, project_path=args.project_path
            )
    finally:
        from app.graph_store import _store

        if _store is not None:
            await _store.close()


if __name__ == "__main__":
    asyncio.run(async_main())
