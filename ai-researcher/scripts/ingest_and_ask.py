"""Incremental Folder-by-Folder Ingestion & Multi-Interface Verification Script.

Appends one manual subfolder at a time into the local FalkorDB knowledge graph
(never resetting the vector/graph database or past experiences), and tests
questions against the AI Researcher across all 3 interfaces:
  1. --mode terminal : Direct ADK InMemoryRunner CLI (one-shot or interactive REPL)
  2. --mode mcp      : Real MCP stdio client -> app.mcp_server (ask_researcher tool)
  3. --mode web      : ADK FastAPI web server (/list-apps + /run) or `adk web` launch
  4. --mode all      : Runs the question across ALL 3 interfaces and prints a summary

Usage Examples:
    # 1. List all manual subfolders in data/ and their ingestion status in FalkorDB:
    uv run python scripts/ingest_and_ask.py --list

    # 2. Test an already-ingested manual across all 3 interfaces (terminal, mcp, web):
    uv run python scripts/ingest_and_ask.py --skip-ingest --mode all -q "What PayPal components and APIs handle card entry and payment orders?"

    # 3. Ingest one folder (append-only) and immediately ask a question in terminal mode:
    uv run python scripts/ingest_and_ask.py data/Imagekit-Plugin --mode terminal -q "How do I configure the ImageKit plugin in Strapi?"

    # 4. Ingest one folder and enter interactive terminal Q&A loop:
    uv run python scripts/ingest_and_ask.py data/Imagekit-Plugin
"""
import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")


def out(msg: str = ""):
    sys.__stdout__.write(msg + "\n")
    sys.__stdout__.flush()


def resolve_folder_path(folder_arg: Optional[str]) -> Path:
    data_root = PROJECT_ROOT / "data"
    if not folder_arg:
        return data_root
    p = Path(folder_arg)
    if p.is_absolute() and p.exists():
        return p
    cand1 = PROJECT_ROOT / p
    if cand1.exists():
        return cand1
    cand2 = data_root / p
    if cand2.exists():
        return cand2
    return cand1


async def list_data_folders():
    from app.ingestion import IngestionPipeline
    from app.graph_store import get_store

    data_root = PROJECT_ROOT / "data"
    store = get_store()
    existing_names = await store.get_existing_episode_names()

    out("\n" + "=" * 78)
    out(f" Manual Subfolders in {data_root}")
    out(" (Append-Only Mode: Existing Graph Nodes & Past Experiences Are Preserved)")
    out("=" * 78)
    out(f"{'Subfolder':<28} | {'Files':>5} | {'Total Chunks':>12} | {'Ingested in DB':>14}")
    out("-" * 78)

    subfolders = sorted([d for d in data_root.iterdir() if d.is_dir()])
    for sub in subfolders:
        pipeline = IngestionPipeline(data_dir=str(sub))
        chunks = pipeline.load_documents()
        files_count = len({c.metadata.get("rel_path") for c in chunks})
        ingested_count = 0
        for c in chunks:
            source_name = c.metadata.get("source", "unknown")
            rel_path = c.metadata.get("rel_path", source_name)
            idx = c.metadata.get("chunk_index", 0)
            if (
                f"doc_{source_name}_{idx}" in existing_names
                or f"doc_{rel_path}_{idx}" in existing_names
            ):
                ingested_count += 1
        status_str = f"{ingested_count}/{len(chunks)}"
        out(f"{sub.name:<28} | {files_count:>5} | {len(chunks):>12} | {status_str:>14}")

    out("=" * 78 + "\n")
    await store.close()


async def run_terminal_query(query: str, record_memory: bool = True) -> str:
    """Mode 1: Run query via ADK InMemoryRunner and ensure experience is saved in memory."""
    from google.adk.runners import InMemoryRunner
    from app.agent import app, memory_store

    runner = InMemoryRunner(app=app)
    events = await runner.run_debug(query, quiet=True)
    response_text = ""
    recorded_by_tool = False

    for event in events:
        if getattr(event, "content", None) and hasattr(event.content, "parts") and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "function_call", None):
                    fn_name = getattr(part.function_call, "name", "")
                    if fn_name == "record_solution_outcome":
                        recorded_by_tool = True
                if hasattr(part, "text") and part.text:
                    response_text += part.text

    answer = response_text.strip()
    if record_memory and answer and not recorded_by_tool and memory_store:
        await memory_store.record_experience(
            scenario=query,
            solution=answer[:500],
            successful=True,
        )
    return answer


async def run_mcp_query(query: str) -> str:
    """Mode 2: Spawn app.mcp_server over MCP stdio and invoke the ask_researcher tool."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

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
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            tool_names = [t.name for t in tools_result.tools]
            if "ask_researcher" not in tool_names:
                raise RuntimeError(f"ask_researcher tool not found in MCP server tools: {tool_names}")
            result = await session.call_tool("ask_researcher", arguments={"query": query})
            texts = [
                getattr(item, "text", str(item))
                for item in (result.content or [])
            ]
            return "\n".join(texts).strip()


async def run_web_query(query: str) -> Tuple[List[str], str]:
    """Mode 3: Test the Google ADK Web FastAPI application (/list-apps and /run) on the active event loop."""
    import httpx
    from google.adk.cli.fast_api import get_fast_api_app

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

        run_resp = await client.post(
            "/run",
            json={
                "appName": "app",
                "userId": "test_user",
                "sessionId": session_id,
                "newMessage": {
                    "role": "user",
                    "parts": [{"text": query}],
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


async def interactive_loop(mode: str):
    out("\n" + "=" * 68)
    out(f" AI Researcher Interactive Q&A (mode={mode} | type 'exit' to quit)")
    out("=" * 68)
    while True:
        sys.__stdout__.write("\nQuestion > ")
        sys.__stdout__.flush()
        line = sys.stdin.readline()
        if not line:
            break
        q = line.strip()
        if not q or q.lower() in {"exit", "quit", "q"}:
            break
        out(f"\nThinking via {mode} interface...")
        if mode == "mcp":
            ans = await run_mcp_query(q)
        elif mode == "web":
            _, ans = await run_web_query(q)
        else:
            ans = await run_terminal_query(q)
        out("\n" + "-" * 68)
        out(ans)
        out("-" * 68)


async def async_main():
    parser = argparse.ArgumentParser(
        description="Append one manual folder into FalkorDB and test across Terminal, MCP, and ADK Web."
    )
    parser.add_argument(
        "folder",
        nargs="?",
        default=None,
        help="Subfolder inside data/ to ingest (e.g., data/Imagekit-Plugin or Paypal-SDK-REST-API).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all manual subfolders in data/ and how many chunks are already in FalkorDB.",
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
        "--launch-web",
        action="store_true",
        help="Launch `uv run adk web` browser server on http://localhost:8000 after ingestion.",
    )
    args = parser.parse_args()

    if args.list:
        await list_data_folders()
        return

    if not args.skip_ingest and args.folder:
        target_dir = resolve_folder_path(args.folder)
        if not target_dir.exists():
            out(f"Error: Folder not found: {target_dir}")
            sys.exit(1)
        out("\n" + "=" * 72)
        out(f" STEP 1: Additive Folder Ingestion -> {target_dir}")
        out(" (Existing vectors, graph nodes, and past experiences are preserved)")
        out("=" * 72)
        from app.ingestion import IngestionPipeline

        pipeline = IngestionPipeline(data_dir=str(target_dir))
        await pipeline.process_all()

    if args.launch_web:
        out("\nLaunching ADK Web UI at http://localhost:8000 (Ctrl+C to stop)...")
        subprocess.run(["uv", "run", "adk", "web"], cwd=str(PROJECT_ROOT), check=False)
        return

    if args.question:
        q = args.question
        if args.mode in ("terminal", "all"):
            out("\n" + "=" * 72)
            out(" [TEST 1/3 — TERMINAL CLI (InMemoryRunner)]")
            out(f" Question: {q}")
            out("=" * 72)
            ans_term = await run_terminal_query(q, record_memory=True)
            out(f"\nTerminal Answer:\n{ans_term}\n")

        if args.mode in ("mcp", "all"):
            out("\n" + "=" * 72)
            out(" [TEST 2/3 — MCP SERVER (stdio -> app.mcp_server -> ask_researcher)]")
            out(f" Question: {q}")
            out("=" * 72)
            ans_mcp = await run_mcp_query(q)
            out(f"\nMCP Server Answer:\n{ans_mcp}\n")

        if args.mode in ("web", "all"):
            out("\n" + "=" * 72)
            out(" [TEST 3/3 — ADK WEB FASTAPI SERVER (/list-apps + /run)]")
            out(f" Question: {q}")
            out("=" * 72)
            apps_list, ans_web = await run_web_query(q)
            out(f"Registered ADK Web Apps: {apps_list}")
            out(f"\nADK Web Answer:\n{ans_web}\n")

        if args.mode == "all":
            out("=" * 72)
            out(" ALL 3 INTERFACES SUMMARY")
            out("=" * 72)
            out(f"  1. Terminal CLI : {'PASS' if ans_term else 'EMPTY'} ({len(ans_term)} chars)")
            out(f"  2. MCP Server   : {'PASS' if ans_mcp else 'EMPTY'} ({len(ans_mcp)} chars)")
            out(f"  3. ADK Web API  : {'PASS' if ans_web else 'EMPTY'} ({len(ans_web)} chars, apps={apps_list})")
            out("=" * 72)
    else:
        await interactive_loop(args.mode)

    from app.graph_store import _store

    if _store is not None:
        await _store.close()


if __name__ == "__main__":
    asyncio.run(async_main())
