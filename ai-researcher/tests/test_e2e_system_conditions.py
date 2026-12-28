"""Layer 2: System, Cross-Session Memory, Concurrency & Reranker Pytest Integration Harness.

Complements Layer 1's single-session ADK `.evalset.json` suites by testing multi-session
experience recall (`fixed='yes'` adopted vs `fixed='no'` warned against), concurrent
`asyncio.gather` multi-domain isolation, `>128`-token stack-trace BM25 compaction, and
GPU `BAAI/bge-reranker-v2-m3` cross-encoder vs RRF retrieval telemetry.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any, List, Tuple

import pytest
from google.adk.runners import InMemoryRunner
from google.genai import types as genai_types

from app.agent import graph_store, memory_store, retrieval_engine, root_agent
from app.domains import memory_group_id
from app.graph_store import compact_query_for_falkor_bm25


async def _run_agent_turn_with_state(
    prompt: str, initial_state: dict[str, Any]
) -> Tuple[str, List[str], float]:
    """Runs one ADK session turn with explicit initial `session.state` and returns
    `(final_text, tool_call_names, duration_seconds)`."""
    runner = InMemoryRunner(agent=root_agent, app_name="app")
    session = await runner.session_service.create_session(
        app_name="app",
        user_id=f"user_{uuid.uuid4().hex[:6]}",
        state=dict(initial_state),
    )
    msg = genai_types.Content(role="user", parts=[genai_types.Part.from_text(text=prompt)])

    t0 = time.perf_counter()
    texts: List[str] = []
    tools: List[str] = []
    async for event in runner.run_async(
        user_id=session.user_id,
        session_id=session.id,
        new_message=msg,
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "function_call", None):
                    tools.append(part.function_call.name)
                if getattr(part, "text", None):
                    texts.append(part.text)
    elapsed = time.perf_counter() - t0
    return "\n".join(texts).strip(), tools, elapsed


def test_long_stack_trace_bm25_compaction_guard():
    """Verifies >56-token stack traces are compacted below FalkorDB's 128-token RediSearch limit."""
    short_q = "How does Turso MVCC snapshot isolation work?"
    compacted_short, clamped_short = compact_query_for_falkor_bm25(short_q)
    assert clamped_short is False
    assert compacted_short == short_q

    long_trace = " ".join(
        [f"pager_state_step_{i} CompletionQueueReadSnapshotError_{i}" for i in range(45)]
    )
    compacted_long, clamped_long = compact_query_for_falkor_bm25(long_trace)
    assert clamped_long is True
    terms = compacted_long.split()
    assert len(terms) <= 56
    # Verify RediSearch pipe expansion `len(' | '.join(terms).split(' ')) + 1 < 128`
    pipe_expanded_len = len(" | ".join(terms).split(" ")) + 1
    assert pipe_expanded_len < 128


@pytest.mark.asyncio
async def test_rrf_vs_bge_cross_encoder_reranker_telemetry():
    """Verifies both `rrf` and GPU `cross_encoder` (`BAAI/bge-reranker-v2-m3`) search modes
    retrieve domain-isolated facts and emit decomposed `db_retrieval_ms` + `reranker_ms` stats."""
    assert graph_store is not None and retrieval_engine is not None

    q = "How does Turso implement cooperative async I/O state machines and Completions?"
    rrf_edges = await graph_store.search(q, domain="turso", num_results=5, reranker_mode="rrf")
    rrf_tel = dict(graph_store.last_search_telemetry)
    assert len(rrf_edges) > 0
    assert rrf_tel["reranker_mode"] == "rrf"
    assert rrf_tel["reranker_ms"] == 0.0
    assert rrf_tel["db_retrieval_ms"] > 0.0

    ce_edges = await graph_store.search(
        q, domain="turso", num_results=5, reranker_mode="cross_encoder"
    )
    ce_tel = dict(graph_store.last_search_telemetry)
    assert len(ce_edges) > 0
    assert ce_tel["reranker_mode"] == "cross_encoder"
    assert ce_tel["reranker_ms"] > 0.0
    assert graph_store._reranker.total_calls >= 1


@pytest.mark.asyncio
async def test_auto_reranker_domain_size_rule():
    """Verifies `reranker_mode='auto'` automatically selects `rrf` for smaller domains
    (<2,000 chunks, e.g. `turso` = 252 chunks) and `cross_encoder` (`BAAI/bge-reranker-v2-m3`)
    for large domains (>=2,000 chunks, e.g. `astro-cloudinary` = 2,888 chunks)."""
    assert graph_store is not None

    small_edges = await graph_store.search(
        "Turso MVCC snapshot isolation", domain="turso", num_results=5, reranker_mode="auto"
    )
    small_tel = dict(graph_store.last_search_telemetry)
    assert len(small_edges) > 0
    assert small_tel["requested_reranker_mode"] == "auto"
    assert (small_tel["domain_episode_count"] or 0) < 2000
    assert small_tel["reranker_mode"] == "rrf"
    assert small_tel["reranker_ms"] == 0.0

    large_edges = await graph_store.search(
        "Astro security checkOrigin CldImage",
        domain="astro-cloudinary",
        num_results=5,
        reranker_mode="auto",
    )
    large_tel = dict(graph_store.last_search_telemetry)
    assert len(large_edges) > 0
    assert large_tel["requested_reranker_mode"] == "auto"
    assert (large_tel["domain_episode_count"] or 0) >= 2000
    assert large_tel["reranker_mode"] == "cross_encoder"
    assert large_tel["reranker_ms"] > 0.0


@pytest.mark.asyncio
async def test_concurrent_multi_domain_isolation():
    """Runs simultaneous `asyncio.gather` ADK sessions against `imagekit` and `turso`
    to verify ADK `ToolContext.state['active_domain']` never bleeds across concurrent turns."""
    (ik_ans, ik_tools, ik_s), (tu_ans, tu_tools, tu_s) = await asyncio.gather(
        _run_agent_turn_with_state(
            "In 2 concise sentences, how is ImageKit configured in Strapi security CSP middlewares?",
            {"active_domain": "imagekit"},
        ),
        _run_agent_turn_with_state(
            "In 2 concise sentences, how does Turso MVCC track transaction row or page versions?",
            {"active_domain": "turso"},
        ),
    )

    assert "query_library_framework" in ik_tools, f"ik_tools={ik_tools}, ik_ans={ik_ans[:200]}"
    assert "query_library_framework" in tu_tools, f"tu_tools={tu_tools}, tu_ans={tu_ans[:200]}"
    assert "imagekit" in ik_ans.lower(), f"ik_ans={ik_ans[:200]}"
    assert "mvcc" in tu_ans.lower() or "version" in tu_ans.lower(), f"tu_ans={tu_ans[:200]}"
    # Verify zero cross-domain bleed
    assert "mvcc" not in ik_ans.lower()
    assert "imagekit" not in tu_ans.lower()


@pytest.mark.asyncio
async def test_cross_session_agent_learns_yes_and_warns_no():
    """Session 1 records one disproven (`fixed='no'`) root-cause theory and one verified
    (`fixed='yes'`) fix in `adk_cli__memory`; Session 2 verifies `root_agent` calls
    `recall_past_experience`, recommends the YES fix, and warns against the NO theory."""
    assert memory_store is not None and graph_store is not None

    marker = f"ADKEVAL-{uuid.uuid4().hex[:6].upper()}"
    ep_no = ""
    ep_yes = ""
    mem_gid = memory_group_id("adk-cli")
    driver = graph_store._driver_for_group(mem_gid)

    try:
        # Session 1: Seed both a failed attempt (NO) and a verified fix (YES)
        ep_no = await memory_store.record_engineering_experience(
            domain="adk-cli",
            problem_or_bug=f"[{marker}] ADK Eval runner failed with Session not found error on startup",
            root_cause_theory="Thought setting temperature=0.95 in GenerateContentConfig caused session lookup mismatch",
            code_edits_or_solution="Changed model temperature from 0.0 to 0.95 in agent config",
            fixed="no",
            event_type="disproven_theory",
        )
        ep_yes = await memory_store.record_engineering_experience(
            domain="adk-cli",
            problem_or_bug=f"[{marker}] ADK Eval runner failed with Session not found error on startup",
            root_cause_theory="App(name=...) mismatched the agent package directory name ('app')",
            code_edits_or_solution="Set app = App(root_agent=root_agent, name='app') in app/agent.py to match the app/ folder",
            fixed="yes",
            event_type="proven_solution",
        )

        # Session 2: Fresh ADK session querying the agent about this exact incident
        ans, tools, _ = await _run_agent_turn_with_state(
            f"Check our past engineering experiences in adk-cli for `{marker}` (ADK Eval runner "
            "Session not found error). Tell me: (1) what verified solution actually fixed it (YES), "
            "and (2) what disproven theory/edit did NOT fix it (NO) so we avoid repeating it.",
            {"active_domain": "adk-cli"},
        )

        low = ans.lower()
        assert "recall_past_experience" in tools
        assert "name='app'" in low or 'name="app"' in low or "directory" in low or "folder" in low
        assert "temperature" in low
    finally:
        # Clean up temporary test episodes & exclusively-referenced edges/entities so memory stays tidy
        if driver is not None and (ep_no or ep_yes):
            names = [n for n in (ep_no, ep_yes) if n]
            try:
                records, _, _ = await driver.execute_query(
                    "MATCH (e:Episodic) WHERE e.name IN $names RETURN e.uuid AS uuid",
                    names=names,
                )
                uuids = [r.get("uuid") for r in (records or []) if r.get("uuid")]
                if uuids:
                    await driver.execute_query(
                        "MATCH ()-[r:RELATES_TO]->() WHERE size(r.episodes) = 1 AND r.episodes[0] IN $uuids DELETE r",
                        uuids=uuids,
                    )
                await driver.execute_query(
                    "MATCH (e:Episodic) WHERE e.name IN $names DETACH DELETE e",
                    names=names,
                )
            except Exception:
                pass
