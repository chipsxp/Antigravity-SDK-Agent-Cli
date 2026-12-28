import sys, builtins
__print = builtins.print
def print(*args, **kwargs):
    kwargs['file'] = sys.stderr
    kwargs.setdefault('flush', True)
    __print(*args, **kwargs)

import asyncio
import datetime
import uuid
from datetime import timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from graphiti_core.nodes import EpisodeType

from .domains import (
    DEFAULT_DOMAIN,
    active_domain_var,
    active_project_var,
    memory_group_id,
    normalize_domain_slug,
)
from .graph_store import get_store


def _project_label(project_path_or_name: Optional[str]) -> str:
    raw = (project_path_or_name or active_project_var.get() or "").strip()
    if not raw:
        return "general"
    p = Path(raw)
    return p.name if p.name else raw


def _normalize_fixed_status(fixed: Any) -> tuple[str, str]:
    """Returns (short_code, descriptive_label) for yes/no/pending verification status."""
    if isinstance(fixed, bool):
        return (
            ("yes", "YES (Verified Fixed)")
            if fixed
            else ("no", "NO (Did NOT Fix — Disproven / Needs New Approach)")
        )
    norm = str(fixed or "").strip().lower()
    if norm in {"yes", "y", "true", "1", "fixed", "pass", "passed", "resolved"}:
        return "yes", "YES (Verified Fixed)"
    if norm in {"no", "n", "false", "0", "failed", "fail", "broken", "unfixed"}:
        return "no", "NO (Did NOT Fix — Disproven / Needs New Approach)"
    return "pending", "PENDING (Recorded During Debugging / Awaiting Verification)"


class ZepMemoryStore:
    """Domain-isolated Graphiti episodic memory store (<domain_slug>__memory).

    Stores structured engineering & E2E experiences—including bugs detected after E2E,
    root-cause theories, code edits/solutions tried, and explicit YES/NO fix outcomes—
    strictly isolated per technical field so unrelated domains never collide.
    """

    def __init__(self):
        self.store = get_store()
        print(f"Initialized Domain-Isolated Memory Store at {self.store.describe()}")

    @property
    def client(self):
        self.store._ensure_active_loop()
        return self.store.client

    def _effective_domain(self, domain: Optional[str] = None) -> str:
        return (domain or active_domain_var.get() or DEFAULT_DOMAIN).strip()

    async def record_engineering_experience(
        self,
        problem_or_bug: str,
        code_edits_or_solution: str = "",
        fixed: Any = "yes",
        root_cause_theory: str = "",
        event_type: str = "proven_solution",
        domain: Optional[str] = None,
        project_name: Optional[str] = None,
        test_command_or_suite: str = "",
    ) -> str:
        """Records a structured bug, root-cause theory, code edit, and yes/no fix outcome
        into `<domain_slug>__memory`."""
        eff_domain = self._effective_domain(domain)
        mem_gid = memory_group_id(eff_domain)
        fixed_code, fixed_label = _normalize_fixed_status(fixed)
        proj = _project_label(project_name)
        safe_event = normalize_domain_slug(event_type or "experience")
        ep_name = f"exp_{normalize_domain_slug(eff_domain)}_{safe_event}_{uuid.uuid4().hex[:8]}"

        if not self.client:
            print(f"[MOCK] Recording {ep_name} in {mem_gid}...")
            return ep_name

        await self.store.setup_schema(mem_gid)

        lines = [
            f"Domain Field: {eff_domain}",
            f"Project: {proj}",
            f"Event Type: {event_type}",
            f"Did Solution/Edit Fix It?: {fixed_label}",
            f"Problem / E2E Bug Detected: {problem_or_bug.strip()}",
        ]
        if root_cause_theory and root_cause_theory.strip():
            lines.append(f"Root Cause Theory: {root_cause_theory.strip()}")
        if code_edits_or_solution and code_edits_or_solution.strip():
            lines.append(f"Code Edits / Solution Applied: {code_edits_or_solution.strip()}")
        if test_command_or_suite and test_command_or_suite.strip():
            lines.append(f"E2E / Test Suite: {test_command_or_suite.strip()}")

        print(
            f"Recording engineering memory {ep_name} -> graph={mem_gid} "
            f"(fixed={fixed_code}, project={proj})..."
        )
        await self.client.add_episode(
            name=ep_name,
            episode_body="\n".join(lines),
            source=EpisodeType.message,
            reference_time=datetime.datetime.now(timezone.utc),
            source_description=(
                f"Engineering memory [{eff_domain}] [project:{proj}] "
                f"[type:{event_type}] [fixed:{fixed_code}]"
            ),
            group_id=mem_gid,
        )
        return ep_name

    async def add_memory(
        self,
        user_input: str,
        agent_response: str,
        metadata: Optional[Dict[str, Any]] = None,
        domain: Optional[str] = None,
    ) -> str:
        """Adds a conversational or operational event to `<domain_slug>__memory`."""
        eff_domain = self._effective_domain(domain)
        mem_gid = memory_group_id(eff_domain)
        proj = _project_label((metadata or {}).get("project"))
        mem_type = (metadata or {}).get("type", "conversation")
        ep_name = f"{normalize_domain_slug(mem_type)}_{normalize_domain_slug(eff_domain)}_{uuid.uuid4().hex[:8]}"

        if not self.client:
            print(f"[MOCK] Adding memory ({mem_gid}): {user_input} -> {agent_response[:50]}...")
            return ep_name

        await self.store.setup_schema(mem_gid)
        print(f"Adding episode {ep_name} to Graphiti memory ({mem_gid})...")
        await self.client.add_episode(
            name=ep_name,
            episode_body=f"User: {user_input}\nAgent: {agent_response}",
            source=EpisodeType.message,
            reference_time=datetime.datetime.now(timezone.utc),
            source_description=f"Agent memory [{eff_domain}] [project:{proj}]",
            group_id=mem_gid,
        )
        return ep_name

    async def record_experience(
        self,
        scenario: str,
        solution: str,
        successful: Any = True,
        domain: Optional[str] = None,
        root_cause_theory: str = "",
        event_type: str = "research_qa",
        project_name: Optional[str] = None,
    ) -> str:
        """Records an outcome into `<domain_slug>__memory`."""
        return await self.record_engineering_experience(
            problem_or_bug=scenario,
            code_edits_or_solution=solution,
            fixed=successful,
            root_cause_theory=root_cause_theory,
            event_type=event_type,
            domain=domain,
            project_name=project_name,
        )

    async def search_memory_async(
        self,
        query: str,
        domain: Optional[str] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """Searches `<domain_slug>__memory` ONLY, returning both Graphiti hybrid facts
        and their backing structured Episodic records (Root Cause Theory, Fixed YES/NO, Code Edits)."""
        eff_domain = self._effective_domain(domain)
        mem_gid = memory_group_id(eff_domain)
        if not self.client:
            return []
        try:
            await self.store.setup_schema(mem_gid)
            edge_results = await self.client.search(
                query, group_ids=[mem_gid], num_results=limit
            )
            driver = self.store._driver_for_group(mem_gid)

            episode_uuids: List[str] = []
            facts: List[str] = []
            for item in edge_results or []:
                fact_txt = getattr(item, "fact", "") or getattr(item, "name", "") or str(item)
                if fact_txt:
                    facts.append(fact_txt)
                for ep_uuid in getattr(item, "episodes", None) or []:
                    if ep_uuid not in episode_uuids:
                        episode_uuids.append(ep_uuid)

            formatted: List[Dict[str, Any]] = []
            seen_names: set[str] = set()

            if episode_uuids:
                records, _, _ = await driver.execute_query(
                    """
                    MATCH (e:Episodic)
                    WHERE e.uuid IN $uuids
                    RETURN e.name AS name, e.content AS content, e.source_description AS source_description, e.created_at AS created_at
                    ORDER BY e.created_at DESC
                    """,
                    uuids=episode_uuids[:limit],
                )
                for r in records or []:
                    ep_name = r.get("name", "")
                    seen_names.add(ep_name)
                    formatted.append(
                        {
                            "content": r.get("content", ""),
                            "metadata": {
                                "episode": ep_name,
                                "domain": eff_domain,
                                "memory_graph": mem_gid,
                                "source_description": r.get("source_description", ""),
                                "created_at": r.get("created_at", ""),
                            },
                        }
                    )

            for f in facts:
                if len(formatted) >= limit + 2:
                    break
                formatted.append(
                    {
                        "content": f"Extracted Fact: {f}",
                        "metadata": {"domain": eff_domain, "memory_graph": mem_gid},
                    }
                )
            return formatted
        except Exception as e:
            print(f"Warning: memory search error in {mem_gid}: {e}")
            return []

    async def list_memories_async(
        self,
        domain: Optional[str] = None,
        limit: int = 15,
    ) -> List[Dict[str, Any]]:
        """Lists the most recent recorded experiences inside `<domain_slug>__memory` (<2ms)."""
        eff_domain = self._effective_domain(domain)
        mem_gid = memory_group_id(eff_domain)
        if not self.client:
            return []
        try:
            driver = self.store._driver_for_group(mem_gid)
            if self.store.backend == "neo4j":
                records, _, _ = await driver.execute_query(
                    """
                    MATCH (e:Episodic {group_id: $group_id})
                    RETURN e.name AS name, e.content AS content, e.source_description AS source_description, e.created_at AS created_at
                    ORDER BY e.created_at DESC
                    LIMIT $limit
                    """,
                    group_id=mem_gid,
                    limit=limit,
                )
            else:
                records, _, _ = await driver.execute_query(
                    """
                    MATCH (e:Episodic)
                    RETURN e.name AS name, e.content AS content, e.source_description AS source_description, e.created_at AS created_at
                    ORDER BY e.created_at DESC
                    LIMIT $limit
                    """,
                    limit=limit,
                )
            items: List[Dict[str, Any]] = []
            for r in records or []:
                items.append(
                    {
                        "name": r.get("name", ""),
                        "content": r.get("content", ""),
                        "source_description": r.get("source_description", ""),
                        "created_at": r.get("created_at", ""),
                        "domain": eff_domain,
                        "memory_graph": mem_gid,
                    }
                )
            return items
        except Exception as e:
            print(f"Warning: could not list memories for {mem_gid}: {e}")
            return []


if __name__ == "__main__":
    print("Testing Domain-Isolated Graphiti Memory Store...")
    zep = ZepMemoryStore()
    asyncio.run(
        zep.record_engineering_experience(
            domain=DEFAULT_DOMAIN,
            problem_or_bug="Sample startup smoke test",
            code_edits_or_solution="uvicorn main:app",
            fixed="yes",
            root_cause_theory="Missing ASGI entrypoint flag",
        )
    )
