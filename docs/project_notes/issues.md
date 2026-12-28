# Issues & Work Log

### 2026-06-25 - Project Architecture Revamp
- **Status**: Completed
- **Description**: Re-architecting the agent's ingestion pipeline to use Graphiti and local inference models (Ollama/LM Studio).
- **Notes**: Added the Project Memory system to maintain institutional knowledge.

### 2026-10-27 - Graph Database Migration to FalkorDB
- **Status**: Completed
- **Description**: Replaced proprietary Neo4j Desktop with FalkorDB (via Docker) and Graphiti `FalkorDriver`, with Neo4j Community (GPLv3) fallback.
- **Notes**: Removed legacy `google-generativeai` and `zep-python` dependencies; made `RetrievalEngine` and `ZepMemoryStore` backend-agnostic; created `docker-compose.yml` with port bindings to `127.0.0.1`.

### 2026-10-28 - MIT License, Neo4j Fallback Verification & Local Root Agent (`gemma4:12b`)
- **Status**: Completed
- **Description**: Added MIT `LICENSE`, verified FalkorDB SSPLv1 terms, verified Neo4j Community fallback (`--profile neo4j`), and updated `root_agent` in `app/agent.py` to use local Ollama `gemma4:12b` via `LocalOpenAILlm`.
- **Notes**: Verified end-to-end `ask_researcher` MCP tool invocation with 100% local inference (`gemma4:12b` + `embeddinggemma-2:latest` + FalkorDB). Ready for full corpus ingestion (2,891 chunks).

### 2026-11-05 - Additive Folder Ingestion, 3-Way Interface Verification & Secret-Free Standalone Backup
- **Status**: Completed
- **Description**: Implemented append-only library ingestion (`get_existing_episode_names()` and `skip_existing=True`), resolved Graphiti `LocalOllamaClient` max token truncation, and added dedicated scripts for first ingestion, progressive manual appending, and multi-turn querying across Terminal, MCP, and ADK Web interfaces.
- **Notes**: Conducted full secret scan across all files, verified zero credentials/tokens committed, sanitized doc placeholders, and pushed complete runnable backup to `local-ai-researcher` branch for instant cloning or zip extraction on local Ollama/LM Studio workstations.

### 2026-12-05 - Multi-Domain Graph Isolation (`web-cms`, `adk-cli`, `3d-modeling`) & Structured E2E Bug/Fix Memory
- **Status**: Completed
- **Description**: Reorganized `ai-researcher/data/` into isolated domain fields (`web-cms`, `adk-cli`, `3d-modeling`), migrated `default_db` losslessly to `web_cms` + `web_cms__memory`, added structured E2E bug/root-cause/code-edit/`fixed=yes|no|pending` memory, added read-only project E2E context & Markdown report generation, exposed 6 MCP tools (`list_domains`, `list_ingested_manuals`, `list_domain_memories`, `record_engineering_experience`, `trigger_ingestion`, `ask_researcher`), and configured `OLLAMA_KEEP_ALIVE="1h"` + `HF_HUB_OFFLINE="1"`.
- **Notes**: Verified zero cross-domain vector or memory leakage across FalkorDB named graphs and verified Terminal, MCP, and ADK Web interfaces.


### 2026-12-18 - HF Re-ingest Resume (turso/strapi/sanity/astro-cloudinary) & 6 Permanent FalkorDB Cypher-Syntax Stragglers
- **Status**: Completed (99.94% ingested) / 6 chunks open
- **Description**: Resumed the overnight HF (DeepSeek Flash) ingestion under FalkorDB. Final ingested counts: turso 252/252, strapi 1626/1626, sanity 4991/4994, astro-cloudinary 2888/2891, imagekit 20/20, paypal-sdk 7/7. During the large-graph runs, FalkorDB defaults (TIMEOUT=1000ms, MAX_QUEUED_QUERIES=25) caused Query timed out / Max pending queries exceeded storms; raised live to TIMEOUT=60000 and MAX_QUEUED_QUERIES=200 (see `ai-researcher/docs/INGESTION_RUNBOOK.md`).
- **Notes**: 6 chunks fail deterministically and are NOT transient timeouts — retrying will not clear them. FalkorDB rejects the generated Cypher with `Syntax error at offset N near <token>`, i.e. an escaping/quoting gap in the Graphiti 0.31.2 FalkorDriver query builder for specific chunk content:
  - sanity: `doc_Sanity-LLMS/llms-full.md_1184` -> Syntax error at offset 170 near 9
  - sanity: `doc_Sanity-LLMS/llms-full.md_2495` -> Syntax error at offset 223 near path
  - sanity: `doc_Sanity-LLMS/llms-full.md_4201` -> Syntax error at offset 114 near under
  - astro-cloudinary: `doc_Astro-Cloudinary/astro-framework.txt_636` -> Syntax error at offset 115 near pattern
  - astro-cloudinary: `doc_Astro-Cloudinary/astro-framework.txt_1692` -> Syntax error at offset 107 near pattern
  - astro-cloudinary: `doc_Astro-Cloudinary/astro-framework.txt_1453` -> Syntax error at offset 159 near underscore
  Fix path: harden FalkorDB value escaping/parameterization in the driver, or ingest these via the Neo4j path (which does not hit this). Tracked for the FalkorDB<->Neo4j backend/failover project.

### 2026-12-27 - 100% Local Ollama Switchover & 5-Gate Multi-Domain E2E Verification (`PASS` — 0 Failures)
- **Status**: Completed
- **Description**: Switched `ai-researcher/.env` back to `LOCAL_LLM_PROVIDER="ollama"` (`qwen3:8b-16k` + `embeddinggemma-2:latest`, `LOCAL_LLM_QUERY_REASONING_EFFORT="none"`), added automatic FalkorDB runtime `TIMEOUT=60000` / `MAX_QUEUED_QUERIES=200` tuning in `app/graph_store.py`, and built `scripts/e2e_verify_all_domains.py` + `tests/test_local_e2e_domains.py`.
- **Notes**: Full `--full-3way` E2E run completed in `306.6s` (`5m 07s`) with **0 failures** across all 6 ingested domains (`9,784 / 9,790` chunks, `19,382` entities, `37,539` fact edges), all 3 interfaces (`Terminal CLI`, `stdio MCP Server`, `ADK Web FastAPI`, plus `switch_domain`), structured `YES`/`NO` memory recall, and cross-domain zero-leakage checks. Report saved at `docs/research_reports/local_all_domains_e2e_report.md`.

### 2026-12-27 - Two-Layer Local Google ADK Evaluation & System E2E Test Harness (`12/12` ADK + `11/11` Pytest `PASS`)
- **Status**: Completed
- **Description**: Built a native `google.adk.evaluation` harness (`app/eval/custom_metrics.py`, `tests/eval/test_config.json`, `domain_qa_golden.evalset.json`, `adversarial_and_abstention.evalset.json`, `scripts/run_adk_eval.py`) synced to `app/` for `adk web` Eval tab compatibility, plus Layer 2 system pytest suite (`tests/test_e2e_system_conditions.py`) and RRF vs. GPU `BAAI/bge-reranker-v2-m3` Cross-Encoder A/B `--compare` benchmarking.
- **Notes**: Quality Flywheel resolved 4 real issues (async event-loop rebinding, first-turn tool enforcement when Ollama ignores `tool_choice='required'`, `top_k=12` multi-concept edge retrieval, and `<=56`-term FalkorDB BM25 stack-trace compaction). Final scores: **12/12 PASSED** in RRF (`correctness=0.9833`, `grounding=0.9667`, `mean_turn=10.79s`) and **12/12 PASSED** in Cross-Encoder (`correctness=0.9833`, `grounding=0.9833`, `mean_turn=11.43s`), plus **11/11 PASSED** across all pytest suites. Scorecards saved at `docs/research_reports/adk_eval_scorecard.md` and `docs/research_reports/adk_eval_scorecard_cross_encoder.md`.

### 2026-12-28 - Persistent RRF vs Cross-Encoder Comparison Report & Automatic Domain-Size Reranker Rule (`auto`)
- **Status**: Completed
- **Description**: Updated `scripts/run_adk_eval.py --compare` to persist Markdown comparison reports (`docs/research_reports/adk_eval_rrf_vs_cross_encoder_comparison.md`), implemented automatic domain-size reranker routing (`SEARCH_RERANKER_MODE="auto"`, `SEARCH_RERANKER_AUTO_MIN_CHUNKS="2000"`) in `app/graph_store.py` and `.env`, added `test_auto_reranker_domain_size_rule` in `tests/test_e2e_system_conditions.py`, and refreshed `docs/project_notes/` + drafted `/learn` skill update proposal.
