# Project Key Facts

### Tech Stack & Services
- **Repository License:** MIT License (public repository for all users)
- **Agent Orchestration:** Google Antigravity (AGY) SDK
- **Knowledge Graph & Memory:** Graphiti (`graphiti-core`)
- **Graph Database:** FalkorDB (primary, SSPLv1 verified) via Docker; Neo4j Community (GPLv3) fallback
- **Web Scraping:** Bright Data MCP

### Local Environment Configuration
- **FalkorDB Default Port:** `6379` (redis protocol, `127.0.0.1`), web browser UI `3000`
- **Neo4j Fallback URI:** `bolt://127.0.0.1:7687`, HTTP `7474`
- **Local Inference Endpoints:** Ollama (`http://localhost:11434/v1`) with `gemma4:12b` (LLM) and `embeddinggemma-2:latest` (768-dim embedder)
- **Document Ingestion Target:** Local absolute paths pointing to markdown directories (`./data`).

### Architecture Topology
- **Ingestion Pipeline:** Uses `ingestion.py` to chunk Markdown documents, then embeds and writes into Graphiti's active graph backend (`falkordb` default or `neo4j` fallback) using local Ollama models (`gemma4:12b` and `embeddinggemma-2:latest`).
- **Validation Engine:** Exposed over FastMCP in `mcp_server.py`. Can be queried via standard agent harnesses.
