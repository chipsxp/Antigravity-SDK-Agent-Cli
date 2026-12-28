# ruff: noqa
# Copyright 2026 Google LLC

import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import asyncio
from pathlib import Path
from typing import Any, Optional
from openai import AsyncOpenAI, BadRequestError

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.integrations.openai import OpenAILlm
from google.adk.tools.tool_context import ToolContext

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


_GREETING_TOKENS = {"hi", "hello", "hey", "thanks", "thank you", "ping"}


def _should_require_initial_tool_call(kwargs: dict[str, Any]) -> bool:
    """Enforces `tool_choice='required'` on the initial user-message step of a turn
    (equivalent to ADK `tool_config(mode='ANY')` for OpenAI-compatible local models)
    so 8B models never answer technical questions from parametric memory without tools."""
    if not kwargs.get("tools") or kwargs.get("tool_choice") not in (None, "auto"):
        return False
    messages = kwargs.get("messages") or []
    if not messages:
        return False
    last_msg = messages[-1]
    if not isinstance(last_msg, dict) or last_msg.get("role") != "user":
        return False
    content = last_msg.get("content")
    text = content if isinstance(content, str) else str(content or "")
    cleaned = text.strip().lower().strip("!.? ")
    if cleaned in _GREETING_TOKENS:
        return False
    return True


class _OllamaCompletionsProxy:
    """Injects deterministic temperature=0, first-step tool enforcement, Ollama keep_alive/num_ctx,
    and QUERY reasoning_effort on ADK Chat Completions."""

    def __init__(self, completions: Any, base_url: str, api_key: str):
        self._completions = completions
        self._is_ollama = is_ollama_endpoint(base_url, api_key)
        self._supports_tool_choice_required = True

    async def create(self, **kwargs: Any) -> Any:
        kwargs.setdefault("temperature", 0.0)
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
        must_call_tool = _should_require_initial_tool_call(kwargs)
        if self._supports_tool_choice_required and must_call_tool:
            forced_kwargs = dict(kwargs)
            forced_kwargs["tool_choice"] = "required"
            try:
                resp = await self._completions.create(**forced_kwargs)
                if kwargs.get("stream") or (
                    resp.choices and getattr(resp.choices[0].message, "tool_calls", None)
                ):
                    return resp
                # Ollama accepts but ignores `tool_choice="required"` on some textbook terms;
                # re-prompt once with an explicit tool-first directive before allowing prose.
                retry_msgs = list(forced_kwargs.get("messages") or []) + [
                    {
                        "role": "system",
                        "content": (
                            "TOOL CALL REQUIRED: Do NOT answer from memory. Invoke the appropriate "
                            "tool (`query_library_framework`, `list_ingested_manuals`, `switch_domain`, "
                            "`recall_past_experience`, `record_solution_outcome`, `read_project_e2e_context`, "
                            "or `write_project_report`) first."
                        ),
                    }
                ]
                retry_kwargs = dict(forced_kwargs)
                retry_kwargs["messages"] = retry_msgs
                return await self._completions.create(**retry_kwargs)
            except BadRequestError:
                self._supports_tool_choice_required = False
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


_LLM_CLIENT_BY_LOOP: dict[int, Any] = {}


class LocalOpenAILlm(OpenAILlm):
    """ADK LLM adapter for local OpenAI-compatible servers (Ollama / LM Studio)."""

    base_url: str = BASE_URL
    api_key: str = API_KEY

    @property
    def _openai_client(self) -> Any:
        try:
            loop_id = id(asyncio.get_running_loop())
        except RuntimeError:
            loop_id = 0
        key = hash((loop_id, self.base_url, self.api_key))
        client = _LLM_CLIENT_BY_LOOP.get(key)
        if client is None:
            raw_client = AsyncOpenAI(base_url=self.base_url, api_key=self.api_key)
            client = _OllamaOpenAIClientProxy(raw_client, self.base_url, self.api_key)
            _LLM_CLIENT_BY_LOOP[key] = client
        return client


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


def _resolve_active_domain(tool_context: Optional[ToolContext] = None) -> str:
    """Resolves the active domain from ADK Session state first (persisting across
    multi-turn `adk web` / `adk eval` sessions), falling back to `active_domain_var`."""
    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        state_dom = str(tool_context.state.get("active_domain") or "").strip()
        if state_dom:
            canonical = match_domain_folder_name(state_dom)
            active_domain_var.set(canonical)
            return canonical
    return (active_domain_var.get() or DEFAULT_DOMAIN).strip()


def _resolve_active_project(tool_context: Optional[ToolContext] = None) -> str:
    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        state_proj = str(tool_context.state.get("active_project") or "").strip()
        if state_proj:
            return state_proj
    return (active_project_var.get() or "").strip()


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


async def switch_domain(domain: str, tool_context: Optional[ToolContext] = None) -> str:
    """
    ONLY call this tool when the user explicitly asks to switch or change the active domain library
    (e.g. 'switch domain to turso'). Do NOT call this tool during normal technical Q&A.
    """
    canonical = match_domain_folder_name(domain)
    available = [d.name for d in discover_domains()]
    active_domain_var.set(canonical)
    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        tool_context.state["active_domain"] = canonical
    return (
        f"Switched active domain to '{canonical}'. "
        f"(Available domain folders under data/: {available})"
    )


async def query_library_framework(
    query: str, tool_context: Optional[ToolContext] = None
) -> str:
    """
    Searches ONLY the active domain's framework manual library in the local Graphiti knowledge graph.
    Use this tool when you need documentation, API patterns, or configuration details for a framework.
    """
    if not retrieval_engine:
        return "Database connection error."
    domain = _resolve_active_domain(tool_context)
    results = await retrieval_engine.search_async(query, domain=domain)

    if not results.get("best_match_chunk"):
        return f"No relevant framework documentation found in domain '{domain}'."

    context = results.get("full_document_context", "")
    return f"Found documentation context in domain '{domain}':\n\n{context}"


async def recall_past_experience(
    scenario: str, tool_context: Optional[ToolContext] = None
) -> str:
    """
    Searches ONLY the active domain's isolated Graphiti memory graph (<domain>__memory)
    for past bugs, E2E failures, root-cause theories, code edits, and whether they fixed the problem (YES/NO).
    Always check this before proposing a fix so you reuse proven solutions and avoid disproven theories.
    """
    if not memory_store:
        return "Database connection error."
    domain = _resolve_active_domain(tool_context)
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
    tool_context: Optional[ToolContext] = None,
) -> str:
    """
    Records an engineering experience—such as an E2E bug detected, a root-cause theory,
    code edits/solutions applied, and whether it fixed the problem ('yes', 'no', or 'pending')—
    into the active domain's isolated memory graph (<domain>__memory).
    """
    if not memory_store:
        return "Database connection error."
    domain = _resolve_active_domain(tool_context)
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


async def read_project_e2e_context(
    subpath: str = "", tool_context: Optional[ToolContext] = None
) -> str:
    """
    Inspects E2E test outputs, failure logs, or project notes inside the active external
    project folder (read-only; never ingests project files into the vector DB).
    """
    proj_raw = _resolve_active_project(tool_context)
    if not proj_raw:
        return "No active project_path is configured for this request."
    try:
        return inspect_project_e2e_files(Path(proj_raw), subpath=subpath)
    except Exception as e:
        return f"Could not inspect project path: {e}"


async def write_project_report(
    filename: str, report_markdown: str, tool_context: Optional[ToolContext] = None
) -> str:
    """
    Writes a Markdown research or E2E analysis report into `<project_path>/docs/research_reports/<filename>`.
    """
    proj_raw = _resolve_active_project(tool_context)
    if not proj_raw:
        return "No active project_path is configured for writing a report."
    try:
        saved = write_markdown_report(Path(proj_raw), filename, report_markdown)
        return f"Saved Markdown report to {saved}"
    except Exception as e:
        return f"Failed to write project report: {e}"


async def _initialize_agent_state(callback_context: CallbackContext) -> None:
    """Initializes ADK session state `active_domain` on turn start so `{active_domain}`
    is always defined across CLI, MCP, ADK Web, and ADK Eval runs."""
    state = callback_context.state
    raw_state_dom = str(state.get("active_domain") or "").strip()
    if not raw_state_dom:
        state["active_domain"] = match_domain_folder_name(
            active_domain_var.get() or DEFAULT_DOMAIN
        )
    else:
        state["active_domain"] = match_domain_folder_name(raw_state_dom)


root_agent = Agent(
    name="root_agent",
    model=LocalOpenAILlm(
        model=LLM_MODEL,
        max_tokens=LLM_MAX_TOKENS,
        base_url=BASE_URL,
        api_key=API_KEY,
    ),
    before_agent_callback=_initialize_agent_state,
    instruction=(
        "You are an AI Document Library & Engineering Memory Researcher organized by isolated technical domains "
        "(such as `strapi`, `turso`, `sanity`, `astro-cloudinary`, `paypal-sdk`, `imagekit`, `adk-cli`, and `3d-modeling`).\n"
        "Active domain library for this session: `{active_domain}`.\n"
        "Follow these rules:\n"
        "1. If asked what domains or manuals are available or ingested so far, call `list_ingested_manuals` immediately.\n"
        "2. Only call `switch_domain` when the user explicitly asks to switch or change the active domain library. "
        "Never auto-switch away from `{active_domain}` merely because a question mentions an integration framework "
        "(for example, asking about Strapi configuration inside the `imagekit` plugin domain, or asking about Astro/Cloudinary inside `astro-cloudinary`).\n"
        "3. Always call `query_library_framework` before answering any framework documentation, architecture, API, or "
        "configuration question (and check `recall_past_experience` when troubleshooting bugs or past E2E failures)—"
        "never answer technical manual questions from parametric memory alone without querying `{active_domain}`.\n"
        "4. If an external `project_path` is provided for E2E test results or project context, use "
        "`read_project_e2e_context` to inspect logs/reports without polluting the graph, and `write_project_report` "
        "when asked to save a report.\n"
        "5. When working on a bug, E2E test failure, or proven solution, record the problem, root-cause theory, "
        "code edits, and `fixed` status (`yes`, `no`, or `pending`) via `record_solution_outcome`.\n"
        "6. Stay strictly grounded in retrieved tool outputs and keep answers focused and concise (120–300 words unless "
        "a full report is requested). NEVER invent code examples, props, syntax, or explanations for tokens or terms in "
        "the user's prompt that do not appear in the retrieved tool outputs; if a prompt includes terms absent from the "
        "retrieved `{active_domain}` context (or if no relevant documentation exists), explicitly note that those terms "
        "are not documented in `{active_domain}` rather than guessing or fabricating API details."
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
