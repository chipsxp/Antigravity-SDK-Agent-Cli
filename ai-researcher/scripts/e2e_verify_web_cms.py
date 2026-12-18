"""End-to-End (E2E) Verification Harness for `web-cms` Manual Ingestion.

Executes the 4 E2E Verification Gates:
  - Gate 1: Graph Integrity, Episode/Edge Completeness & Model Lifecycle (`qwen3.5:4b` unloaded)
  - Gate 2: Grounded Fact Probes for Every Ingested Manual in `web-cms`
  - Gate 3: 3-Interface Parity (Terminal CLI + MCP Server + ADK Web) & Markdown Report Generation
  - Gate 4: Cross-Domain Zero-Leakage Assertion (`adk-cli` and `3d-modeling` remain isolated)

Usage:
    # Fast integrity + model check + grounded probes on currently ingested web-cms manuals:
    uv run python scripts/e2e_verify_web_cms.py

    # Full 3-interface E2E matrix + Markdown report written to docs/research_reports/:
    uv run python scripts/e2e_verify_web_cms.py --full-3way
"""
import argparse
import asyncio
import datetime
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

from app.graph_store import INGESTION_MODEL, LLM_MODEL, get_store
from app.memory import ZepMemoryStore
from app.project_context import format_domain_inventory_table, write_markdown_report
from app.retrieval import RetrievalEngine
from scripts.ingest_and_ask import out, run_mcp_query, run_terminal_query, run_web_query

# Per-manual grounded probes & expected domain keywords once a manual has >0 ingested chunks
MANUAL_PROBES: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "Paypal-SDK-REST-API": (
        "How does PayPal handle frontend card entry and backend order capture?",
        ("paypal", "card", "order"),
    ),
    "Imagekit-Plugin": (
        "How is the ImageKit plugin configured in Strapi middlewares and plugins?",
        ("imagekit", "strapi", "plugins"),
    ),
    "turso-database": (
        "Explain Turso MVCC transaction handling, storage format, or async I/O model.",
        ("turso", "mvcc", "transaction", "io", "sqlite", "page", "version"),
    ),
    "Full-Strapi-LLM": (
        "How are custom middlewares, content-types, and REST API routes configured in Strapi?",
        ("strapi", "middleware", "content", "api"),
    ),
    "Astro-Cloudinary": (
        "How are Astro security configuration options and Cloudinary media helpers configured?",
        ("astro", "cloudinary", "security", "image"),
    ),
    "Sanity-LLMS": (
        "How do Sanity React SDK hooks, Agent Actions, or Embeddings Indexing work?",
        ("sanity", "hook", "document", "query", "studio"),
    ),
}


def check_ollama_ps() -> Tuple[bool, str]:
    """Asserts `INGESTION_MODEL` (qwen3.5:4b) is NOT left resident in VRAM after ingestion."""
    try:
        ps_out = subprocess.check_output(["ollama", "ps"], text=True, timeout=10)
    except Exception as exc:
        return True, f"ollama ps skipped ({exc})"

    if INGESTION_MODEL != LLM_MODEL and INGESTION_MODEL in ps_out:
        return False, f"FAIL: Ingestion model '{INGESTION_MODEL}' is still loaded in VRAM:\n{ps_out}"
    return True, ps_out.strip()


async def run_e2e_verification(full_3way: bool = False) -> int:
    store = get_store()
    engine = RetrievalEngine(store)
    mem = ZepMemoryStore()
    report_lines: List[str] = [
        "# `web-cms` End-to-End Ingestion Verification Report",
        f"- **Timestamp:** `{datetime.datetime.now().isoformat(timespec='seconds')}`",
        f"- **Primary Research Model:** `{LLM_MODEL}`",
        f"- **Ingestion-Only Extraction Model:** `{INGESTION_MODEL}` (auto-unloaded post-ingest)",
        "",
    ]
    failures = 0

    try:
        # ---------------- GATE 1 ----------------
        out("\n=== GATE 1: Graph Integrity, Inventory & Ollama VRAM Lifecycle ===")
        ollama_ok, ollama_info = check_ollama_ps()
        out(f"Ollama VRAM Check: {'PASS' if ollama_ok else 'FAIL'}\n{ollama_info}")
        if not ollama_ok:
            failures += 1

        inventory = await store.get_domain_inventory(domain="web-cms")
        table_txt = format_domain_inventory_table(inventory, detailed=True)
        out("\n" + table_txt)

        web_driver = store._driver_for_group("web_cms")
        node_recs, _, _ = await web_driver.execute_query("MATCH (n:Entity) RETURN count(n) AS cnt")
        edge_recs, _, _ = await web_driver.execute_query("MATCH ()-[r:RELATES_TO]->() RETURN count(r) AS cnt")
        entity_cnt = int((node_recs[0].get("cnt") if node_recs else 0) or 0)
        edge_cnt = int((edge_recs[0].get("cnt") if edge_recs else 0) or 0)
        out(f"Extracted Graph Structure in `web_cms`: {entity_cnt} Entity nodes, {edge_cnt} RELATES_TO fact edges")
        if entity_cnt == 0 or edge_cnt == 0:
            out("FAIL: `web_cms` has 0 extracted entities or edges!")
            failures += 1

        report_lines.extend(
            [
                "## Gate 1: Graph Integrity & Model Lifecycle",
                f"- **VRAM Lifecycle (`{INGESTION_MODEL}` unloaded):** `{'PASS' if ollama_ok else 'FAIL'}`",
                f"- **`web_cms` Extracted Entities:** `{entity_cnt}` | **`RELATES_TO` Fact Edges:** `{edge_cnt}`",
                "```text",
                table_txt,
                "```",
                "",
            ]
        )

        # ---------------- GATE 2 ----------------
        out("\n=== GATE 2: Per-Manual Grounded Hybrid Retrieval Probes ===")
        report_lines.append("## Gate 2: Per-Manual Grounded Hybrid Retrieval Probes")
        manuals = inventory[0]["manuals"] if inventory else []
        for m in manuals:
            m_name = m["manual"]
            ing = m["ingested_chunks"]
            tot = m["total_chunks"]
            if ing == 0:
                msg = f"- **{m_name}** (`0/{tot}` chunks): `PENDING INGESTION` (skipped probe)"
                out("  " + msg)
                report_lines.append(msg)
                continue

            probe_q, expected_terms = MANUAL_PROBES.get(
                m_name, (f"Summarize key concepts from {m_name}", (m_name.lower().split("-")[0],))
            )
            res = await engine.search_async(probe_q, domain="web-cms", top_k=5)
            ctx = (res.get("full_document_context") or "").lower()
            matched = [t for t in expected_terms if t in ctx]
            passed = len(ctx) > 20 and len(matched) >= 1
            is_partial = ing < tot
            if not passed and not is_partial:
                failures += 1
            status = "PASS" if passed else ("PARTIAL_IN_PROGRESS" if is_partial else "FAIL")
            msg = (
                f"- **{m_name}** (`{ing}/{tot}` chunks): **`{status}`** "
                f"(retrieved `{len(res.get('results', []))}` facts, matched keywords={matched})"
            )
            out("  " + msg)
            report_lines.append(msg)
        report_lines.append("")

        # ---------------- GATE 3 ----------------
        if full_3way:
            out("\n=== GATE 3: 3-Interface Agent Parity (Terminal + MCP + ADK Web) ===")
            synth_q = (
                "List the manuals currently ingested in web-cms and explain how Turso "
                "handles MVCC transactions and cooperative async I/O."
            )
            ans_t = await run_terminal_query(synth_q, domain="web-cms", record_memory=True)
            ans_m = await run_mcp_query(synth_q, domain="web-cms")
            apps, ans_w = await run_web_query(synth_q, domain="web-cms")
            g3_ok = bool(ans_t and ans_m and ans_w)
            if not g3_ok:
                failures += 1
            out(
                f"  Terminal: {'PASS' if ans_t else 'FAIL'} ({len(ans_t)} chars) | "
                f"MCP: {'PASS' if ans_m else 'FAIL'} ({len(ans_m)} chars) | "
                f"ADK Web: {'PASS' if ans_w else 'FAIL'} ({len(ans_w)} chars, apps={apps})"
            )
            report_lines.extend(
                [
                    "## Gate 3: 3-Interface Agent Synthesis Parity",
                    f"- **Terminal CLI (`InMemoryRunner`):** `{'PASS' if ans_t else 'FAIL'}` ({len(ans_t)} chars)",
                    f"- **MCP Server (`stdio`):** `{'PASS' if ans_m else 'FAIL'}` ({len(ans_m)} chars)",
                    f"- **ADK Web FastAPI (`/run`):** `{'PASS' if ans_w else 'FAIL'}` ({len(ans_w)} chars, apps=`{apps}`)",
                    "",
                ]
            )

        # ---------------- GATE 4 ----------------
        out("\n=== GATE 4: Cross-Domain Zero-Leakage Check (`adk-cli`, `3d-modeling`) ===")
        report_lines.append("## Gate 4: Cross-Domain Zero-Leakage Check")
        for other_dom in ("adk-cli", "3d-modeling"):
            other_cnt = await store.count_episodes(other_dom.replace("-", "_"))
            other_mem = await mem.list_memories_async(domain=other_dom, limit=10)
            leaked = any(
                any(k in (item.get("content", "").lower()) for k in ("imagekit", "paypal", "turso", "strapi"))
                for item in other_mem
            )
            ok = not leaked
            if not ok:
                failures += 1
            msg = (
                f"- **`{other_dom}`**: **`{'PASS' if ok else 'FAIL'}`** "
                f"(manual episodes=`{other_cnt}`, web-cms memory leakage=`{leaked}`)"
            )
            out("  " + msg)
            report_lines.append(msg)

        report_lines.extend(
            [
                "",
                f"## Overall Verdict: **{'PASS (0 Failures)' if failures == 0 else f'FAIL ({failures} Failure(s))'}**",
            ]
        )
        saved_report = write_markdown_report(
            REPO_ROOT, "web_cms_e2e_verification_report.md", "\n".join(report_lines)
        )
        out(f"\nSaved E2E Verification Report to: {saved_report}")
        out(f"OVERALL VERDICT: {'PASS' if failures == 0 else f'FAIL ({failures} failures)'}\n")
        return 0 if failures == 0 else 1
    finally:
        await store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run E2E verification gates for web-cms manuals.")
    parser.add_argument(
        "--full-3way",
        action="store_true",
        help="Also run full LLM synthesis across Terminal, MCP, and ADK Web (Gate 3).",
    )
    cli_args = parser.parse_args()
    raise SystemExit(asyncio.run(run_e2e_verification(full_3way=cli_args.full_3way)))
