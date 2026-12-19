r"""Resumable sequential domain re-ingester.

Usage (use ai-researcher/.venv Python 3.12 + graphiti-core 0.31.2; NOT the repo-root .venv):
    .\.venv\Scripts\python.exe reingest_run.py turso strapi [sanity astro-cloudinary ...]
    # or, from ai-researcher/:  uv run python reingest_run.py turso strapi [...]
    # See docs/INGESTION_RUNBOOK.md

Each domain is ingested into its own isolated FalkorDB graph via the existing
append-only pipeline (skip_existing=True), so this is fully resumable: re-running
continues where a previous run left off, and stopping mid-run is safe.
"""

import asyncio
import sys
import time
import traceback

from app.ingestion import IngestionPipeline


async def ingest_domain(dom: str) -> None:
    start = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n===== INGEST START '{dom}' @ {start} =====", flush=True)
    t0 = time.time()
    try:
        pipeline = IngestionPipeline(data_dir=dom, domain=dom)
        chunks = await pipeline.process_all()
        print(
            f"===== INGEST DONE '{dom}': {len(chunks)} chunks in {time.time() - t0:.0f}s =====",
            flush=True,
        )
    except Exception as exc:  # never let one domain abort the rest
        print(f"===== INGEST FAILED '{dom}': {exc} =====", flush=True)
        traceback.print_exc()


async def main(domains) -> None:
    for dom in domains:
        await ingest_domain(dom)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
