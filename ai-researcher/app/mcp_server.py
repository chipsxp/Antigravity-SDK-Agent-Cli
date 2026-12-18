import asyncio
import sys
from pathlib import Path
from typing import Optional, Set

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

from google.adk.runners import InMemoryRunner

from .agent import app as researcher_app, graph_store, memory_store
from .domains import (
    DEFAULT_DOMAIN,
    active_domain_var,
    active_project_var,
    match_domain_folder_name,
    resolve_domain_and_path,
    turn_recorded_var,
)
from .project_context import format_domain_inventory_table, write_markdown_report

# Create the MCP Server (compatible with both mcp 2.x MCPServer and mcp 1.x FastMCP)
mcp = FastMCP("AI_Researcher_Deep_Agent")

# Strong references for in-flight background memory persistence tasks
_background_tasks: Set[asyncio.Task] = set()


def _schedule_background_experience(
    domain: str,
    query: str,
    response_text: str,
    project_path: Optional[str] = None,
) -> None:
    if not memory_store or not response_text.strip():
        return

    async def _persist():
        try:
            await memory_store.record_engineering_experience(
                problem_or_bug=query,
                code_edits_or_solution=response_text[:800],
                fixed="yes",
                event_type="research_qa",
                domain=domain,
                project_name=project_path,
            )
        except Exception as err:
            print(
                f"[MCP Server] Background memory recording warning ({domain}): {err}",
                file=sys.stderr,
                flush=True,
            )

    task = asyncio.create_task(_persist())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def flush_background_tasks(timeout: float = 45.0) -> None:
    """Awaits any pending background experience writes on clean shutdown."""
    if not _background_tasks:
        return
    pending = list(_background_tasks)
    await asyncio.wait(pending, timeout=timeout)


@mcp.tool()
async def list_domains() -> str:
    """
    Lists all domain manual libraries (e.g. web-cms, adk-cli, 3d-modeling),
    their isolated FalkorDB graph names, manual folder counts, ingested chunk progress,
    and isolated engineering experience counts (<1 second).
    """
    if not graph_store:
        return "Graph store is not initialized."
    inventory = await graph_store.get_domain_inventory(domain=None)
    return format_domain_inventory_table(inventory, detailed=False)


@mcp.tool()
async def list_ingested_manuals(domain: Optional[str] = None) -> str:
    """
    Returns an instant (<1s) breakdown of every manual subfolder in `domain`
    (or across all domains if omitted), showing Files, Total Chunks, Ingested Chunks,
    and saved experience count in `<domain>__memory`.
    """
    if not graph_store:
        return "Graph store is not initialized."
    inventory = await graph_store.get_domain_inventory(domain=domain)
    return format_domain_inventory_table(inventory, detailed=True)


@mcp.tool()
async def list_domain_memories(domain: Optional[str] = None, limit: int = 15) -> str:
    """
    Lists recent recorded engineering experiences, E2E bugs, root-cause theories,
    code edits, and YES/NO fix outcomes stored in `domain`'s isolated memory graph.
    """
    if not memory_store:
        return "Memory store is not initialized."
    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    items = await memory_store.list_memories_async(domain=eff_domain, limit=limit)
    if not items:
        return f"No recorded experiences yet in domain '{eff_domain}'."

    lines = [
        f"=== Isolated Experience Memory for Domain '{eff_domain}' ({len(items)} shown) ==="
    ]
    for idx, item in enumerate(items, start=1):
        lines.append(
            f"\n[{idx}] {item['name']} ({item.get('created_at', '')})\n"
            f"Source: {item.get('source_description', '')}\n"
            f"{item.get('content', '')}"
        )
    return "\n".join(lines)


@mcp.tool()
async def record_engineering_experience(
    domain: str,
    problem_or_bug: str,
    code_edits_or_solution: str = "",
    fixed: str = "pending",
    root_cause_theory: str = "",
    event_type: str = "e2e_bug",
    project_path: Optional[str] = None,
    test_command_or_suite: str = "",
) -> str:
    """
    Records a bug detected (including after E2E tests), root-cause theory, attempted or proven
    code edits/solutions, and whether it fixed the issue ('yes', 'no', or 'pending') into
    `domain`'s isolated Graphiti memory graph (`<domain_slug>__memory`).
    """
    if not memory_store:
        return "Memory store is not initialized."
    eff_domain = match_domain_folder_name(domain)
    ep_name = await memory_store.record_engineering_experience(
        problem_or_bug=problem_or_bug,
        code_edits_or_solution=code_edits_or_solution,
        fixed=fixed,
        root_cause_theory=root_cause_theory,
        event_type=event_type,
        domain=eff_domain,
        project_name=project_path,
        test_command_or_suite=test_command_or_suite,
    )
    return (
        f"Recorded '{ep_name}' in isolated memory graph for domain '{eff_domain}' "
        f"(event_type={event_type!r}, fixed={fixed!r})."
    )


@mcp.tool()
async def trigger_ingestion(
    domain: Optional[str] = None,
    manual: Optional[str] = None,
    folder: Optional[str] = None,
) -> str:
    """
    Appends markdown/text manuals from `data/<domain>/<manual>` (or `data/<domain>`)
    into `domain`'s isolated Graphiti knowledge graph without touching other domains.
    """
    target_arg = manual or folder
    resolved_domain, data_dir = resolve_domain_and_path(
        target=target_arg, explicit_domain=domain
    )
    print(
        f"[MCP Server] Triggering additive ingestion (domain={resolved_domain}, path={data_dir})...",
        file=sys.stderr,
        flush=True,
    )
    try:
        from .ingestion import IngestionPipeline

        pipeline = IngestionPipeline(data_dir=str(data_dir), domain=resolved_domain)
        chunks = await pipeline.process_all()
        return (
            f"Successfully ensured {len(chunks)} chunks from {data_dir} "
            f"are in isolated domain '{resolved_domain}'."
        )
    except Exception as e:
        return f"Failed to ingest documents into domain '{resolved_domain}': {e}"


@mcp.tool()
async def ask_researcher(
    query: str,
    domain: Optional[str] = None,
    project_path: Optional[str] = None,
    save_report_path: Optional[str] = None,
) -> str:
    """
    Ask the AI Researcher a question scoped strictly to `domain` (defaults to DEFAULT_DOMAIN, e.g. 'web-cms').
    Queries `domain`'s manual graph and `domain`'s isolated engineering memory, optionally inspects
    E2E/test results in `project_path`, optionally saves a Markdown report to `save_report_path`,
    and deterministically persists the experience in the background.
    """
    eff_domain = match_domain_folder_name(domain or DEFAULT_DOMAIN)
    eff_project = (project_path or "").strip()
    print(
        f"[MCP Server] ask_researcher(domain={eff_domain!r}, project_path={eff_project!r}): {query}",
        file=sys.stderr,
        flush=True,
    )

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
        effective_prompt = "\n".join(prompt_parts)

        runner = InMemoryRunner(app=researcher_app)
        response_text = ""

        events = await runner.run_debug(effective_prompt, quiet=True)
        for event in events:
            if getattr(event, "content", None):
                if hasattr(event.content, "parts") and event.content.parts:
                    for part in event.content.parts:
                        if getattr(part, "function_call", None):
                            if getattr(part.function_call, "name", "") == "record_solution_outcome":
                                turn_recorded_var.set(True)
                        if hasattr(part, "text") and part.text:
                            response_text += part.text
                else:
                    response_text += str(event.content)

        answer = response_text.strip()

        if save_report_path and eff_project and answer:
            try:
                saved_file = write_markdown_report(
                    Path(eff_project), save_report_path, answer
                )
                answer += f"\n\n---\n*Saved report to `{saved_file}`*"
            except Exception as rep_err:
                answer += f"\n\n---\n*Warning: could not save report: {rep_err}*"

        if answer and not turn_recorded_var.get():
            _schedule_background_experience(
                domain=eff_domain,
                query=query,
                response_text=answer,
                project_path=eff_project or None,
            )

        return answer
    except Exception as e:
        return f"The AI Researcher encountered an error processing your query in domain '{eff_domain}': {e}"
    finally:
        active_domain_var.reset(dom_token)
        active_project_var.reset(proj_token)
        turn_recorded_var.reset(rec_token)


if __name__ == "__main__":
    try:
        mcp.run()
    finally:
        try:
            asyncio.run(flush_background_tasks(timeout=15.0))
        except Exception:
            pass
