# ruff: noqa
# Copyright 2026 Google LLC

import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

from functools import cached_property
from pathlib import Path
from typing import Any
from openai import AsyncOpenAI

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.integrations.openai import OpenAILlm

from .domains import (
    DEFAULT_DOMAIN,
    active_domain_var,
    active_project_var,
    discover_domains,
    match_domain_folder_name,
    turn_recorded_var,
)
from .graph_store import (
    API_KEY,
    BASE_URL,
    LLM_MAX_TOKENS,
    LLM_MODEL,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_NUM_CTX,
    QUERY_REASONING_EFFORT,
    get_store,
    is_ollama_endpoint,
)
from .memory import ZepMemoryStore
from .project_context import (
    format_domain_inventory_table,
    inspect_project_e2e_files,
    write_markdown_report,
)
from .retrieval import RetrievalEngine


class _OllamaCompletionsProxy:
    """Injects Ollama keep_alive/num_ctx and the QUERY reasoning_effort on ADK Chat Completions."""

    def __init__(self, completions: Any, base_url: str, api_key: str):
        self._completions = completions
        self._is_ollama = is_ollama_endpoint(base_url, api_key)

    async def create(self, **kwargs: Any) -> Any:
        if self._is_ollama:
            if QUERY_REASONING_EFFORT and "reasoning_effort" not in kwargs:
                kwargs["reasoning_effort"] = QUERY_REASONING_EFFORT
            if OLLAMA_KEEP_ALIVE or OLLAMA_NUM_CTX:
                extra = dict(kwargs.get("extra_body") or {})
                if OLLAMA_KEEP_ALIVE:
                    extra.setdefault("keep_alive", OLLAMA_KEEP_ALIVE)
                if OLLAMA_NUM_CTX:
                    opts = dict(extra.get("options") or {})
                    opts.setdefault("num_ctx", OLLAMA_NUM_CTX)
                    extra["options"] = opts
                kwargs["extra_body"] = extra
        return await self._completions.create(**kwargs)


class _OllamaChatProxy:
    def __init__(self, chat: Any, base_url: str, api_key: str):
        self.completions = _OllamaCompletionsProxy(chat.completions, base_url, api_key)


class _OllamaOpenAIClientProxy:
    def __init__(self, client: AsyncOpenAI, base_url: str, api_key: str):
        self._client = client
        self.chat = _OllamaChatProxy(client.chat, base_url, api_key)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._client, item)


class LocalOpenAILlm(OpenAILlm):
    """ADK LLM adapter for local OpenAI-compatible servers (Ollama / LM Studio)."""

    base_url: str = BASE_URL
    api_key: str = API_KEY

    @cached_property
    def _openai_client(self) -> Any:
        raw_client = AsyncOpenAI(base_url=self.base_url, api_key=self.api_key)
        return _OllamaOpenAIClientProxy(raw_client, self.base_url, self.api_key)


# Initialize backing stores (singleton shared across all domains)
try:
    graph_store = get_store()
    retrieval_engine = RetrievalEngine(graph_store)
    memory_store = ZepMemoryStore()
except Exception as e:
    print(f"Warning: Backing stores not initialized. Ensure environment variables are set. {e}")
    graph_store = None
    retrieval_engine = None
    memory_store = None


async def list_ingested_manuals(domain: str = "") -> str:
    """
    Lists the domain libraries (e.g. web-cms, adk-cli, 3d-modeling) and which manuals
    and chunk counts have been ingested into FalkorDB so far, plus saved experience counts.
    Use this tool immediately whenever asked what manuals or domains are available or ingested.
    """
    if not graph_store:
        return "Database connection error."
    target_domain = domain.strip() if domain and domain.strip() else None
    inventory = await graph_store.get_domain_inventory(domain=target_domain)
    return format_domain_inventory_table(inventory, detailed=True)


async def switch_domain(domain: str) -> str:
    """
    Switches the active domain library (e.g. 'web-cms', 'adk-cli', '3d-modeling') for the
    current session so subsequent manual queries and memories stay strictly within that field.
    """
    canonical = match_domain_folder_name(domain)
    available = [d.name for d in discover_domains()]
    active_domain_var.set(canonical)
    return (
        f"Switched active domain to '{canonical}'. "
        f"(Available domain folders under data/: {available})"
    )


async def query_library_framework(query: str) -> str:
    """
    Searches ONLY the active domain's framework manual library in the local Graphiti knowledge graph.
    Use this tool when you need documentation, API patterns, or configuration details for a framework.
    """
    if not retrieval_engine:
        return "Database connection error."
    domain = active_domain_var.get() or DEFAULT_DOMAIN
    results = await retrieval_engine.search_async(query, domain=domain)

    if not results.get("best_match_chunk"):
        return f"No relevant framework documentation found in domain '{domain}'."

    context = results.get("full_document_context", "")
    return f"Found documentation context in domain '{domain}':\n\n{context}"


async def recall_past_experience(scenario: str) -> str:
    """
    Searches ONLY the active domain's isolated Graphiti memory graph (<domain>__memory)
    for past bugs, E2E failures, root-cause theories, code edits, and whether they fixed the problem (YES/NO).
    Always check this before proposing a fix so you reuse proven solutions and avoid disproven theories.
    """
    if not memory_store:
        return "Database connection error."
    domain = active_domain_var.get() or DEFAULT_DOMAIN
    results = await memory_store.search_memory_async(scenario, domain=domain)
    if not results:
        return f"No past engineering experiences found in domain '{domain}' for this scenario."

    formatted = [
        f"Past experience ({domain}):\n{r.get('content')}\nMetadata: {r.get('metadata')}"
        for r in results
    ]
    return "\n\n---\n\n".join(formatted)


async def record_solution_outcome(
    problem_or_bug: str,
    code_edits_or_solution: str,
    fixed: str = "yes",
    root_cause_theory: str = "",
    event_type: str = "proven_solution",
) -> str:
    """
    Records an engineering experience—such as an E2E bug detected, a root-cause theory,
    code edits/solutions applied, and whether it fixed the problem ('yes', 'no', or 'pending')—
    into the active domain's isolated memory graph (<domain>__memory).
    """
    if not memory_store:
        return "Database connection error."
    domain = active_domain_var.get() or DEFAULT_DOMAIN
    ep_name = await memory_store.record_engineering_experience(
        problem_or_bug=problem_or_bug,
        code_edits_or_solution=code_edits_or_solution,
        fixed=fixed,
        root_cause_theory=root_cause_theory,
        event_type=event_type,
        domain=domain,
    )
    turn_recorded_var.set(True)
    return f"Recorded experience '{ep_name}' in isolated memory graph for domain '{domain}' (fixed={fixed})."


async def read_project_e2e_context(subpath: str = "") -> str:
    """
    Inspects E2E test outputs, failure logs, or project notes inside the active external
    project folder (read-only; never ingests project files into the vector DB).
    """
    proj_raw = (active_project_var.get() or "").strip()
    if not proj_raw:
        return "No active project_path is configured for this request."
    try:
        return inspect_project_e2e_files(Path(proj_raw), subpath=subpath)
    except Exception as e:
        return f"Could not inspect project path: {e}"


async def write_project_report(filename: str, report_markdown: str) -> str:
    """
    Writes a Markdown research or E2E analysis report into `<project_path>/docs/research_reports/<filename>`.
    """
    proj_raw = (active_project_var.get() or "").strip()
    if not proj_raw:
        return "No active project_path is configured for writing a report."
    try:
        saved = write_markdown_report(Path(proj_raw), filename, report_markdown)
        return f"Saved Markdown report to {saved}"
    except Exception as e:
        return f"Failed to write project report: {e}"


root_agent = Agent(
    name="root_agent",
    model=LocalOpenAILlm(
        model=LLM_MODEL,
        max_tokens=LLM_MAX_TOKENS,
        base_url=BASE_URL,
        api_key=API_KEY,
    ),
    instruction=(
        "You are an AI Document Library & Engineering Memory Researcher organized by isolated technical domains "
        "(such as `web-cms`, `adk-cli`, and `3d-modeling`).\n"
        "Follow these rules:\n"
        "1. If asked what domains or manuals are available or ingested so far, call `list_ingested_manuals` immediately.\n"
        "2. When researching a technical question or bug, check `recall_past_experience` to see prior bugs, "
        "root-cause theories, and whether prior code edits fixed them (`YES` vs `NO`), and call "
        "`query_library_framework` to retrieve official framework documentation from the active domain.\n"
        "3. If an external `project_path` is provided for E2E test results or project context, use "
        "`read_project_e2e_context` to inspect logs/reports without polluting the graph, and `write_project_report` "
        "when asked to save a report.\n"
        "4. When working on a bug, E2E test failure, or proven solution, record the problem, root-cause theory, "
        "code edits, and `fixed` status (`yes`, `no`, or `pending`) via `record_solution_outcome`."
    ),
    tools=[
        list_ingested_manuals,
        switch_domain,
        query_library_framework,
        recall_past_experience,
        record_solution_outcome,
        read_project_e2e_context,
        write_project_report,
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)
