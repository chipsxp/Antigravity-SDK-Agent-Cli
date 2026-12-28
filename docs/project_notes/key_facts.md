# Project Key Facts

### Tech Stack & Services (Updated 2026-12-28)
- **Repository License:** MIT License (public repository for all users)
- **Agent Orchestration:** Google ADK (`google-adk[gcp,eval] >= 2.0.0`) & Google Antigravity (AGY) SDK
- **Knowledge Graph & Memory:** Graphiti (`graphiti-core[falkordb] >= 0.31.2`)
- **Graph Database:** FalkorDB (primary, SSPLv1 verified) via Docker (`TIMEOUT=60000ms`, `MAX_QUEUED_QUERIES=200` auto-configured); Neo4j Community (GPLv3) fallback
- **Web Scraping:** Bright Data MCP (optional)

### Local Environment & Hardware Configuration (Updated 2026-12-28)
- **FalkorDB Default Port:** `6379` (Redis protocol, `127.0.0.1`), web browser UI `3000`
- **Neo4j Fallback URI:** `bolt://127.0.0.1:7687`, HTTP `7474`
- **Local Inference Endpoints:** Ollama (`http://localhost:11434/v1`) running `qwen3:8b-16k` (`LOCAL_LLM_QUERY_REASONING_EFFORT="none"`, `OLLAMA_NUM_CTX="16384"`, `OLLAMA_KEEP_ALIVE="1h"`) co-resident in 16 GB Quadro RTX 5000 Max-Q VRAM alongside `embeddinggemma-2:latest` (768-dim embedder) and on-demand GPU `LazyBGERerankerClient` (`BAAI/bge-reranker-v2-m3`, `HF_HUB_OFFLINE="1"`).
- **Automatic Domain-Size Reranker Rule (`SEARCH_RERANKER_MODE="auto"`):** Domains with `< 2,000` ingested chunks (`SEARCH_RERANKER_AUTO_MIN_CHUNKS="2000"`) use fast Reciprocal Rank Fusion (`rrf`, `0 ms` extra latency); domains with `>= 2,000` chunks (`astro-cloudinary`, `sanity`, and future large libraries) automatically activate the GPU BGE Cross-Encoder (`cross_encoder`).
- **Ingested Domain Corpus (`9,784 / 9,790` chunks = `99.94%`, `19,382` entities, `37,539` fact edges):** `paypal-sdk` (`7/7`), `imagekit` (`20/20`), `turso` (`252/252`), `strapi` (`1,626/1,626`, default domain), `astro-cloudinary` (`2,888/2,891`), and `sanity` (`4,991/4,994`), plus ready folders `adk-cli` and `3d-modeling`. Each domain maps to `<domain_slug>` (manuals) and `<domain_slug>__memory` (bugs, root-cause theories, code edits, and `fixed: yes|no|pending` outcomes).

### Architecture & Evaluation Topology (Updated 2026-12-28)
- **Ingestion Pipeline:** `app/ingestion.py` chunks Markdown manuals additively (`skip_existing=True`) with truncated-JSON salvage and Redis `BGSAVE` snapshot persistence.
- **MCP & Web Interfaces:** Exposed via 6 stdio MCP tools in `app/mcp_server.py` (`list_domains`, `list_ingested_manuals`, `list_domain_memories`, `record_engineering_experience`, `trigger_ingestion`, `ask_researcher`) and `uv run adk web` (`app = App(root_agent=root_agent, name="app")`).
- **Two-Layer Local ADK Eval & E2E Harness:** Layer 1 (`scripts/run_adk_eval.py`, `app/eval/custom_metrics.py`, `tests/eval/*.evalset.json`) runs native `google.adk.evaluation` with local Ollama `qwen3:8b-16k` judges and `--compare` Markdown reports (`docs/research_reports/`); Layer 2 (`tests/test_e2e_system_conditions.py`) tests cross-session `YES`/`NO` recall, `asyncio.gather` concurrency, BM25 compaction, and auto-reranker routing.
