# ruff: noqa
# Copyright 2026 Google LLC

import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    __print(*args, **kwargs)

import os
from functools import cached_property
from openai import AsyncOpenAI

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.labs.openai import OpenAILlm

from .retrieval import RetrievalEngine
from .graph_store import (
    get_store,
    BASE_URL,
    API_KEY,
    LLM_MODEL,
    LLM_MAX_TOKENS,
)
from .memory import ZepMemoryStore


class LocalOpenAILlm(OpenAILlm):
    """ADK LLM adapter for local OpenAI-compatible servers (Ollama / LM Studio)."""

    base_url: str = BASE_URL
    api_key: str = API_KEY

    @cached_property
    def _openai_client(self) -> AsyncOpenAI:
        return AsyncOpenAI(base_url=self.base_url, api_key=self.api_key)


# Initialize backing stores
try:
    graph_store = get_store()
    retrieval_engine = RetrievalEngine(graph_store)
    memory_store = ZepMemoryStore()
except Exception as e:
    print(f"Warning: Backing stores not initialized. Ensure environment variables are set. {e}")
    # Still creating dummies so the agent file can be loaded by tools
    graph_store = None
    retrieval_engine = None
    memory_store = None

async def query_library_framework(query: str) -> str:
    """
    Searches the developer's framework library (stored in the local Graphiti knowledge graph) for information.
    Use this tool when you need to understand how a framework works or find documentation.
    """
    if not retrieval_engine: return "Database connection error."
    results = await retrieval_engine.search_async(query)
    
    if not results.get("best_match_chunk"):
        return "No relevant framework documentation found."
        
    context = results.get("full_document_context", "")
    return f"Found documentation context:\n\n{context}"

async def recall_past_experience(scenario: str) -> str:
    """
    Searches the Graphiti memory store for past solutions and experiences related to a scenario.
    Use this tool to see if you have solved a similar problem before.
    """
    if not memory_store: return "Database connection error."
    results = await memory_store.search_memory_async(scenario)
    if not results:
        return "No past experience found for this scenario."
        
    formatted = [f"Past experience: {r.get('content')} (Metadata: {r.get('metadata')})" for r in results]
    return "\n\n".join(formatted)

async def record_solution_outcome(scenario: str, solution: str, successful: bool) -> str:
    """
    Records an experience into the Zep memory store for future Graphiti validation.
    Use this tool after you provide a solution to track its outcome.
    """
    if not memory_store: return "Database connection error."
    await memory_store.record_experience(scenario, solution, successful)
    return "Successfully recorded experience to memory."


root_agent = Agent(
    name="root_agent",
    model=LocalOpenAILlm(
        model=LLM_MODEL,
        max_tokens=LLM_MAX_TOKENS,
        base_url=BASE_URL,
        api_key=API_KEY,
    ),
    instruction=(
        "You are an AI Document Library Researcher. "
        "Your goal is to help the developer match scenarios with solutions by "
        "absorbing documentation from a scraped framework library and recalling past experiences. "
        "When asked a question, you should first check `recall_past_experience` to see if a solution exists. "
        "If not, use `query_library_framework` to find the relevant documentation. "
        "Once a solution is found and verified, you MUST use `record_solution_outcome` to record it."
    ),
    tools=[query_library_framework, recall_past_experience, record_solution_outcome],
)

app = App(
    root_agent=root_agent,
    name="app",
)
