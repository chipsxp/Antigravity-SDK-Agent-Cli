"""Option 1: 100% Local Ollama Multi-Domain End-to-End (E2E) Verification Harness.

Verifies all 6 ingested framework domains (`paypal-sdk`, `imagekit`, `turso`, `strapi`,
`astro-cloudinary`, `sanity`) running 100% locally on Ollama (`qwen3:8b-16k` +
`embeddinggemma-2:latest`) and FalkorDB across 5 E2E Gates:

  - Gate 1: Local-Only Provider Guard, FalkorDB Large-Graph Config, GPU VRAM & 6-Domain Audit
  - Gate 2: Grounded Hybrid Retrieval + Local Agent Q&A Across All 6 Ingested Domains
  - Gate 3: 3-Interface Parity (Terminal CLI + Live stdio MCP Server + ADK Web FastAPI) + switch_domain
  - Gate 4: Isolated Domain Engineering Memory Lifecycle (Background Q&A + Structured YES/NO Recall)
  - Gate 5: Cross-Domain Zero-Leakage & Project E2E Report Output

Usage:
    # Fast (<30s) Gate 1 + Gate 2 Retrieval + Gate 5 Isolation Audit:
    uv run python scripts/e2e_verify_all_domains.py

    # Full 5-Gate Local E2E Verification (All 6 Domain Agent Q&As + All 3 Interfaces + Memory Lifecycle):
    uv run python scripts/e2e_verify_all_domains.py --full-3way
"""
import argparse
import asyncio
import datetime
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env", override=True)

import redis

from app.domains import manuals_group_id, memory_group_id
from app.graph_store import (
    API_KEY,
    BASE_URL,
    EMBEDDING_BASE_URL,
    EMBEDDING_MODEL,
    LLM_MODEL,
    LLM_PROVIDER,
    QUERY_REASONING_EFFORT,
    ensure_falkordb_large_graph_config,
    get_store,
    is_ollama_endpoint,
)
from app.memory import ZepMemoryStore
from app.project_context import inspect_project_e2e_files, write_markdown_report
from app.retrieval import RetrievalEngine
from scripts.ingest_and_ask import out, run_mcp_query, run_terminal_query, run_web_query

# All 6 ingested production framework domains: (domain, probe_question, expected_keywords)
DOMAIN_PROBES: List[Tuple[str, str, Tuple[str, ...]]] = [
    (
        "paypal-sdk",
        "How does PayPal handle frontend card entry and backend REST order creation and capture?",
        ("paypal", "card", "order", "sdk", "api"),
    ),
    (
        "imagekit",
        "How is the ImageKit plugin configured in Strapi plugins and security CSP middlewares?",
        ("imagekit", "strapi", "plugin", "security", "domain", "media"),
    ),
    (
        "turso",
        "Explain how Turso implements MVCC transaction versions and cooperative async I/O state machines.",
        ("turso", "mvcc", "transaction", "io", "state", "completion", "page", "version"),
    ),
    (
        "strapi",
        "How do custom middlewares, Content-Types, and the Document Service or REST API work in Strapi?",
        ("strapi", "middleware", "content", "document", "api", "route", "controller"),
    ),
    (
        "astro-cloudinary",
        "How are Astro security configuration options (such as checkOrigin) and Cloudinary image components used?",
        ("astro", "cloudinary", "security", "origin", "image", "config"),
    ),
    (
        "sanity",
        "How do Sanity GROQ queries, Sanity React SDK hooks, Agent Actions, or Embeddings Indexing work?",
        ("sanity", "groq", "hook", "document", "query", "studio", "embedding", "agent"),
    ),
]


def query_gpu_and_ollama_status() -> Tuple[str, str]:
    ollama_txt = "unavailable"
    gpu_txt = "unavailable"
    try:
        ollama_txt = subprocess.check_output(["ollama", "ps"], text=True, timeout=10).strip()
    except Exception as exc:
        ollama_txt = f"ollama ps notice: {exc}"
    try:
        gpu_txt = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.free,memory.total",
                "--format=csv,noheader",
            ],
            text=True,
            timeout=10,
        ).strip()
    except Exception as exc:
        gpu_txt = f"nvidia-smi notice: {exc}"
    return ollama_txt, gpu_txt


async def run_all_domains_e2e(full_3way: bool = False) -> int:
    t_suite_start = time.time()
    store = get_store()
    engine = RetrievalEngine(store)
    mem = ZepMemoryStore()
    failures = 0

    host = os.environ.get("FALKORDB_HOST", "localhost")
    port = int(os.environ.get("FALKORDB_PORT", "6379"))
    password = os.environ.get("FALKORDB_PASSWORD") or None

    report_lines: List[str] = [
        "# Local Multi-Domain End-to-End (E2E) Verification Report",
        "",
        f"- **Timestamp:** `{datetime.datetime.now().isoformat(timespec='seconds')}`",
        f"- **Active Provider (`LOCAL_LLM_PROVIDER`):** `{LLM_PROVIDER}` (`{BASE_URL}`)",
        f"- **Local Research Model (`LOCAL_LLM_MODEL`):** `{LLM_MODEL}` (`reasoning_effort={QUERY_REASONING_EFFORT}`)",
        f"- **Local Embedding Model (`LOCAL_EMBEDDING_MODEL`):** `{EMBEDDING_MODEL}` (`{EMBEDDING_BASE_URL}`)",
        f"- **Mode:** `{'Full 5-Gate 3-Interface Suite (--full-3way)' if full_3way else 'Fast Retrieval & Isolation Audit'}`",
        "",
    ]

    try:
        # =====================================================================
        # GATE 1: Local Provider Guard, FalkorDB Config & 6-Domain Graph Audit
        # =====================================================================
        out("\n" + "=" * 82)
        out(" GATE 1: 100% Local Stack Guard, FalkorDB Config & 6-Domain Graph Structure Audit")
        out("=" * 82)

        is_local_llm = LLM_PROVIDER == "ollama" and is_ollama_endpoint(BASE_URL, API_KEY)
        is_local_emb = is_ollama_endpoint(EMBEDDING_BASE_URL, "ollama")
        if not (is_local_llm and is_local_emb):
            out(f"  [FAIL] Non-local endpoint detected: provider={LLM_PROVIDER}, base_url={BASE_URL}")
            failures += 1
        else:
            out(f"  [PASS] 100% Local Inference Verified: provider='{LLM_PROVIDER}', url='{BASE_URL}', model='{LLM_MODEL}'")

        falkor_cfg = ensure_falkordb_large_graph_config(host=host, port=port, password=password)
        cfg_ok = (falkor_cfg.get("timeout_ms") or 0) >= 60000 and (
            falkor_cfg.get("max_queued_queries") or 0
        ) >= 200
        if not cfg_ok:
            failures += 1
        out(
            f"  [{'PASS' if cfg_ok else 'FAIL'}] FalkorDB Large-Graph Config: "
            f"TIMEOUT={falkor_cfg.get('timeout_ms')}ms, MAX_QUEUED_QUERIES={falkor_cfg.get('max_queued_queries')}"
        )

        inventory = await store.get_domain_inventory(domain=None)
        inv_by_name: Dict[str, Dict[str, Any]] = {item["domain"]: item for item in inventory}

        report_lines.extend(
            [
                "## Gate 1: Local Provider, FalkorDB Tuning & 6-Domain Structure Audit",
                f"- **100% Local Inference Check:** `{'PASS' if (is_local_llm and is_local_emb) else 'FAIL'}` (`{LLM_MODEL}` + `{EMBEDDING_MODEL}` @ `{BASE_URL}`)",
                f"- **FalkorDB Large-Graph Config:** `{'PASS' if cfg_ok else 'FAIL'}` (`TIMEOUT={falkor_cfg.get('timeout_ms')}ms`, `MAX_QUEUED_QUERIES={falkor_cfg.get('max_queued_queries')}`)",
                "",
                "| Domain | Graph | Ingested / Total Chunks | Completion | Entities | Fact Edges | Memories | Status |",
                "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        total_ingested_all = 0
        total_chunks_all = 0
        total_entities_all = 0
        total_edges_all = 0

        out(
            f"\n  {'Domain':<18} | {'Chunks':>11} | {'Pct':>7} | {'Entities':>8} | {'Edges':>8} | {'Status'}"
        )
        out("  " + "-" * 72)

        for dom_name, _, _ in DOMAIN_PROBES:
            item = inv_by_name.get(dom_name)
            if not item:
                out(f"  {dom_name:<18} | MISSING DOMAIN FOLDER!")
                failures += 1
                continue

            ing = item["ingested_chunks"]
            tot = item["total_chunks"]
            mem_cnt = item["memory_episodes"]
            pct = (ing / tot * 100.0) if tot > 0 else 0.0

            drv = store._driver_for_group(manuals_group_id(dom_name))
            n_rec, _, _ = await drv.execute_query("MATCH (n:Entity) RETURN count(n) AS cnt")
            e_rec, _, _ = await drv.execute_query("MATCH ()-[r:RELATES_TO]->() RETURN count(r) AS cnt")
            ent_cnt = int((n_rec[0].get("cnt") if n_rec else 0) or 0)
            edg_cnt = int((e_rec[0].get("cnt") if e_rec else 0) or 0)

            total_ingested_all += ing
            total_chunks_all += tot
            total_entities_all += ent_cnt
            total_edges_all += edg_cnt

            dom_ok = tot > 0 and (ing / tot) >= 0.998 and ent_cnt > 0 and edg_cnt > 0
            if not dom_ok:
                failures += 1
            st_lbl = "PASS" if dom_ok else "FAIL"
            out(
                f"  {dom_name:<18} | {f'{ing}/{tot}':>11} | {pct:>6.2f}% | "
                f"{ent_cnt:>8} | {edg_cnt:>8} | {st_lbl}"
            )
            report_lines.append(
                f"| **`{dom_name}`** | `{manuals_group_id(dom_name)}` | `{ing} / {tot}` | "
                f"`{pct:.2f}%` | `{ent_cnt:,}` | `{edg_cnt:,}` | `{mem_cnt}` | **`{st_lbl}`** |"
            )

        overall_pct = (total_ingested_all / total_chunks_all * 100.0) if total_chunks_all else 0.0
        out("  " + "-" * 72)
        out(
            f"  {'TOTAL (6 Domains)':<18} | {f'{total_ingested_all}/{total_chunks_all}':>11} | "
            f"{overall_pct:>6.2f}% | {total_entities_all:>8} | {total_edges_all:>8} |"
        )
        report_lines.extend(
            [
                f"| **Total (6 Domains)** | — | **`{total_ingested_all:,} / {total_chunks_all:,}`** | "
                f"**`{overall_pct:.2f}%`** | **`{total_entities_all:,}`** | **`{total_edges_all:,}`** | — | — |",
                "",
            ]
        )

        # =====================================================================
        # GATE 2: Grounded Hybrid Retrieval & Local Agent Q&A Across All 6 Domains
        # =====================================================================
        out("\n" + "=" * 82)
        out(" GATE 2: Grounded Hybrid Retrieval & Local Agent Synthesis Across All 6 Domains")
        out("=" * 82)
        report_lines.extend(
            [
                "## Gate 2: Grounded Retrieval & Local `qwen3:8b-16k` Agent Q&A (All 6 Domains)",
                "",
                "| Domain | Hybrid Search Latency | Facts Retrieved | Agent Q&A Latency | Answer Length | Matched Keywords | Status |",
                "| :--- | :---: | :---: | :---: | :---: | :--- | :---: |",
            ]
        )

        for dom_name, probe_q, expected_kw in DOMAIN_PROBES:
            t0 = time.time()
            ret = await engine.search_async(probe_q, domain=dom_name, top_k=5)
            ret_ms = (time.time() - t0) * 1000.0
            ret_ctx = (ret.get("full_document_context") or "").lower()
            ret_hits = len(ret.get("results") or [])
            matched_ret = [k for k in expected_kw if k in ret_ctx]

            agent_sec_str = "skipped"
            agent_len = 0
            agent_ok = True
            matched_all = list(matched_ret)

            if full_3way:
                t_ag = time.time()
                ans = await run_terminal_query(probe_q, domain=dom_name, record_memory=False)
                ag_sec = time.time() - t_ag
                agent_sec_str = f"{ag_sec:.1f}s"
                agent_len = len(ans)
                ans_low = ans.lower()
                for k in expected_kw:
                    if k in ans_low and k not in matched_all:
                        matched_all.append(k)
                agent_ok = agent_len > 80 and any(k in ans_low for k in expected_kw)

            probe_ok = ret_hits >= 1 and len(matched_ret) >= 1 and agent_ok
            if not probe_ok:
                failures += 1
            st_lbl = "PASS" if probe_ok else "FAIL"
            out(
                f"  [{st_lbl}] {dom_name:<17} | search={ret_ms:>6.0f}ms ({ret_hits} facts) | "
                f"agent={agent_sec_str:>7} ({agent_len:>4} chars) | keywords={matched_all[:4]}"
            )
            report_lines.append(
                f"| **`{dom_name}`** | `{ret_ms:.0f} ms` | `{ret_hits}` | `{agent_sec_str}` | "
                f"`{agent_len}` chars | `{', '.join(matched_all[:5])}` | **`{st_lbl}`** |"
            )
        report_lines.append("")

        # =====================================================================
        # GATE 3: 3-Interface End-to-End Parity + Mid-Session `switch_domain`
        # =====================================================================
        if full_3way:
            out("\n" + "=" * 82)
            out(" GATE 3: 3-Interface End-to-End Parity (Terminal + MCP + ADK Web) + switch_domain")
            out("=" * 82)
            parity_domain = "strapi"
            parity_q = (
                "How do custom middlewares and the Document Service API work in Strapi? "
                "Give a concise summary."
            )

            t1 = time.time()
            ans_term = await run_terminal_query(parity_q, domain=parity_domain, record_memory=True)
            dt_term = time.time() - t1

            t2 = time.time()
            ans_mcp = await run_mcp_query(parity_q, domain=parity_domain)
            dt_mcp = time.time() - t2

            t3 = time.time()
            apps_list, ans_web = await run_web_query(parity_q, domain=parity_domain)
            dt_web = time.time() - t3

            # Also verify `switch_domain` tool from `strapi` -> `sanity`
            t4 = time.time()
            ans_switch = await run_terminal_query(
                "Use the `switch_domain` tool to switch to the `sanity` domain, then query "
                "the library to explain how GROQ queries filter documents in Sanity.",
                domain="strapi",
                record_memory=False,
            )
            dt_switch = time.time() - t4
            switch_ok = len(ans_switch) > 60 and (
                "sanity" in ans_switch.lower() or "groq" in ans_switch.lower()
            )

            term_ok = len(ans_term) > 80 and "strapi" in ans_term.lower()
            mcp_ok = len(ans_mcp) > 80 and "strapi" in ans_mcp.lower()
            web_ok = len(ans_web) > 80 and "app" in apps_list

            for ok_flag in (term_ok, mcp_ok, web_ok, switch_ok):
                if not ok_flag:
                    failures += 1

            out(f"  [{'PASS' if term_ok else 'FAIL'}] 1. Terminal CLI (InMemoryRunner) : {dt_term:.1f}s ({len(ans_term)} chars)")
            out(f"  [{'PASS' if mcp_ok else 'FAIL'}] 2. MCP Server (stdio ask_researcher): {dt_mcp:.1f}s ({len(ans_mcp)} chars)")
            out(f"  [{'PASS' if web_ok else 'FAIL'}] 3. ADK Web FastAPI (/list-apps+/run): {dt_web:.1f}s ({len(ans_web)} chars, apps={apps_list})")
            out(f"  [{'PASS' if switch_ok else 'FAIL'}] 4. Mid-Session switch_domain(sanity): {dt_switch:.1f}s ({len(ans_switch)} chars)")

            report_lines.extend(
                [
                    "## Gate 3: 3-Interface Parity & Dynamic `switch_domain`",
                    "",
                    "| Interface / Capability | Target Domain | Latency | Output Size | Status |",
                    "| :--- | :--- | :---: | :---: | :---: |",
                    f"| **1. Terminal CLI (`InMemoryRunner`)** | `{parity_domain}` | `{dt_term:.1f} s` | `{len(ans_term)}` chars | **`{'PASS' if term_ok else 'FAIL'}`** |",
                    f"| **2. MCP Server (`stdio` -> `ask_researcher`)** | `{parity_domain}` | `{dt_mcp:.1f} s` | `{len(ans_mcp)}` chars | **`{'PASS' if mcp_ok else 'FAIL'}`** |",
                    f"| **3. ADK Web FastAPI (`/list-apps` + `/run`)** | `{parity_domain}` | `{dt_web:.1f} s` | `{len(ans_web)}` chars (`apps={apps_list}`) | **`{'PASS' if web_ok else 'FAIL'}`** |",
                    f"| **4. Mid-Session `switch_domain('sanity')`** | `strapi` -> `sanity` | `{dt_switch:.1f} s` | `{len(ans_switch)}` chars | **`{'PASS' if switch_ok else 'FAIL'}`** |",
                    "",
                ]
            )

        # =====================================================================
        # GATE 4: Isolated Engineering Memory Lifecycle (Write + YES/NO Recall)
        # =====================================================================
        if full_3way:
            out("\n" + "=" * 82)
            out(" GATE 4: Isolated Domain Engineering Memory Lifecycle (Disproven NO -> Proven YES)")
            out("=" * 82)
            ephemeral_dom = "e2e-local-memtest"
            r_clean = redis.Redis(host=host, port=port, password=password, socket_timeout=5)
            try:
                t_m = time.time()
                await mem.record_engineering_experience(
                    domain=ephemeral_dom,
                    event_type="code_fix_attempt",
                    problem_or_bug="E2E Astro SSR form POST failed with 403 Forbidden behind reverse proxy",
                    root_cause_theory="Suspected missing CORS middleware header on API endpoint",
                    code_edits_or_solution="Added Access-Control-Allow-Origin: * in response headers",
                    fixed="no",
                    project_name="astro-shop-e2e",
                )
                await mem.record_engineering_experience(
                    domain=ephemeral_dom,
                    event_type="proven_solution",
                    problem_or_bug="E2E Astro SSR form POST failed with 403 Forbidden behind reverse proxy",
                    root_cause_theory="Astro security.checkOrigin rejected mismatched X-Forwarded-Host origin",
                    code_edits_or_solution="Configured Astro adapter trustProxy and matching site origin URL",
                    fixed="yes",
                    project_name="astro-shop-e2e",
                )
                listed = await mem.list_memories_async(domain=ephemeral_dom, limit=10)
                recalled = await mem.search_memory_async(
                    "Astro SSR form POST 403 Forbidden checkOrigin reverse proxy",
                    domain=ephemeral_dom,
                    limit=5,
                )
                strapi_mems = await mem.list_memories_async(domain="strapi", limit=10)
                dt_mem = time.time() - t_m

                combined_listed = "\n".join(m.get("content", "") for m in listed)
                mem_ok = (
                    len(listed) == 2
                    and "NO (Did NOT Fix" in combined_listed
                    and "YES (Verified Fixed)" in combined_listed
                    and len(recalled) >= 1
                    and len(strapi_mems) >= 1  # Gate 3 persisted background Q&A memory in strapi__memory!
                )
                if not mem_ok:
                    failures += 1
                out(
                    f"  [{'PASS' if mem_ok else 'FAIL'}] Structured YES/NO Memory Write & Hybrid Recall: "
                    f"{dt_mem:.1f}s (ephemeral={len(listed)} episodes, recalled={len(recalled)}, "
                    f"strapi__memory={len(strapi_mems)} background Q&A episode(s))"
                )
                report_lines.extend(
                    [
                        "## Gate 4: Isolated Engineering Memory Lifecycle",
                        f"- **Structured Bug/Root-Cause (`fixed='no'` -> `fixed='yes'`) Write & Recall:** `{'PASS' if mem_ok else 'FAIL'}` (`{dt_mem:.1f} s`)",
                        f"- **Deterministic `strapi__memory` Persistence (from Gate 3 Q&A):** `{len(strapi_mems)}` episode(s) verified",
                        "",
                    ]
                )
            finally:
                r_clean.delete(memory_group_id(ephemeral_dom))
                r_clean.delete(manuals_group_id(ephemeral_dom))

        # =====================================================================
        # GATE 5: Cross-Domain Physical Zero-Leakage & E2E Report Writer
        # =====================================================================
        out("\n" + "=" * 82)
        out(" GATE 5: Cross-Domain Physical Zero-Leakage & Project E2E Context Security")
        out("=" * 82)

        # 5a. Empty domain `3d-modeling` must return 0 facts when queried for Strapi/Sanity/Turso
        empty_res = await engine.search_async(
            "Strapi middlewares Sanity GROQ Turso MVCC", domain="3d-modeling", top_k=5
        )
        empty_clean = len(empty_res.get("results") or []) == 0

        # 5b. `paypal-sdk` graph must have 0 Turso MVCC or Sanity GROQ leakage
        paypal_cross = await engine.search_async(
            "Turso MVCC B-tree page header Sanity GROQ Studio", domain="paypal-sdk", top_k=5
        )
        paypal_ctx = (paypal_cross.get("full_document_context") or "").lower()
        paypal_clean = ("mvcc" not in paypal_ctx) and ("groq" not in paypal_ctx)

        # 5c. Project E2E context inspector must block `ai-researcher/.env` while reading `README.md`
        env_blocked = False
        try:
            inspect_project_e2e_files(PROJECT_ROOT, ".env")
        except ValueError:
            env_blocked = True
        readme_ok = "AI Researcher" in inspect_project_e2e_files(PROJECT_ROOT, "README.md")

        g5_ok = empty_clean and paypal_clean and env_blocked and readme_ok
        if not g5_ok:
            failures += 1

        out(f"  [{'PASS' if empty_clean else 'FAIL'}] `3d-modeling` zero cross-domain manual leakage (hits={len(empty_res.get('results') or [])})")
        out(f"  [{'PASS' if paypal_clean else 'FAIL'}] `paypal-sdk` physical isolation from Turso MVCC & Sanity GROQ")
        out(f"  [{'PASS' if (env_blocked and readme_ok) else 'FAIL'}] Project E2E inspector blocks `.env` secrets & reads project docs")

        ollama_txt, gpu_txt = query_gpu_and_ollama_status()
        total_elapsed = time.time() - t_suite_start

        report_lines.extend(
            [
                "## Gate 5: Cross-Domain Zero-Leakage & Project Context Security",
                f"- **`3d-modeling` Empty-Graph Isolation (`0` leaked Strapi/Sanity/Turso facts):** `{'PASS' if empty_clean else 'FAIL'}`",
                f"- **`paypal-sdk` Cross-Graph Isolation (`0` leaked Turso MVCC / Sanity GROQ facts):** `{'PASS' if paypal_clean else 'FAIL'}`",
                f"- **Project E2E Context Inspector (`.env` blocked, Markdown readable):** `{'PASS' if (env_blocked and readme_ok) else 'FAIL'}`",
                "",
                "## Local GPU & Ollama Runtime Snapshot (Post-Run)",
                f"- **GPU (`nvidia-smi`):** `{gpu_txt}`",
                "```text",
                ollama_txt,
                "```",
                "",
                f"## Final Verdict: **{'PASS (0 Failures)' if failures == 0 else f'FAIL ({failures} Failure(s))'}** *(Total Runtime: `{total_elapsed:.1f} s`)*",
            ]
        )

        saved_report = write_markdown_report(
            REPO_ROOT, "local_all_domains_e2e_report.md", "\n".join(report_lines)
        )
        out("\n" + "=" * 82)
        out(f" Saved Full E2E Report -> {saved_report}")
        out(
            f" FINAL VERDICT: {'PASS (0 Failures)' if failures == 0 else f'FAIL ({failures} Failure(s))'} "
            f"in {total_elapsed:.1f}s"
        )
        out("=" * 82 + "\n")
        return 0 if failures == 0 else 1
    finally:
        await store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run 100% local Ollama multi-domain E2E verification across all 6 ingested domains."
    )
    parser.add_argument(
        "--full-3way",
        action="store_true",
        help="Run full local LLM agent Q&A across all 6 domains, all 3 interfaces, and memory lifecycle.",
    )
    cli_args = parser.parse_args()
    raise SystemExit(asyncio.run(run_all_domains_e2e(full_3way=cli_args.full_3way)))
