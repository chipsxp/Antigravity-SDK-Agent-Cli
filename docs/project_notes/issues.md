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

