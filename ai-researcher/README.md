# AI Researcher (Domain-Isolated Local Graphiti MCP Server)

> [!IMPORTANT]
> **New to Python, Docker, Ollama, or MCP?**
> Read our **[Step-by-Step Novice Getting Started Guide (`GETTING_STARTED_GUIDE.md`)](GETTING_STARTED_GUIDE.md)** for a complete walkthrough from installation to domain-isolated folder ingestion, E2E report generation, and multi-interface Q&A.

> [!WARNING]
> **Run ingestion with the correct interpreter.** Use `ai-researcher/.venv` (Python 3.12, `graphiti-core 0.31.2`). The repo-root `.venv` is Python 3.14 and has **no** `graphiti_core`, so bare `python reingest_run.py` fails if the repo-root venv is active. Full details: [`docs/INGESTION_RUNBOOK.md`](docs/INGESTION_RUNBOOK.md).
The **AI Researcher** is a 100% local Model Context Protocol (MCP) server and agent built on **Google ADK**, **Zep Graphiti**, and **FalkorDB** (with **Neo4j Community Edition** as an optional fallback). It organizes documentation into **strictly isolated technical domain libraries** (`web-cms`, `adk-cli`, `3d-modeling`, and extensible custom domains) backed by local **Ollama** inference (`gemma4:12b` + `embeddinggemma-2:latest`, kept warm via `OLLAMA_KEEP_ALIVE="1h"`) and offline-cached GPU cross-encoder reranking (`BAAI/bge-reranker`, `HF_HUB_OFFLINE="1"`).

Each domain gets **two physically separate FalkorDB graphs** inside the single local container:
1. **`<domain_slug>`** (e.g., `web_cms`, `adk_cli`, `3d_modeling`) — framework manual chunks, extracted entities, and facts.
2. **`<domain_slug>__memory`** (e.g., `web_cms__memory`, `adk_cli__memory`, `3d_modeling__memory`) — structured engineering & E2E experiences (bugs detected, root-cause theories, code edits, and `YES`/`NO`/`PENDING` fix outcomes).

> **License:** Licensed under the **MIT License** (see [`LICENSE`](LICENSE) and [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)).

---

## 1. Prerequisites & Setup

```bash
ollama pull gemma4:12b
ollama pull embeddinggemma-2:latest

cd ai-researcher
ollama create gemma4:12b-16k -f Modelfile.gemma4-16k
cp .env.example .env
uv sync
docker compose up -d
```

* **Zero-Swap Pinned `gemma4:12b-16k` + Lazy GPU Reranker:** `Modelfile.gemma4-16k` creates a zero-copy 16K-context alias (`num_ctx=16384`) enforced even on `/v1/chat/completions`, and `LazyBGERerankerClient` avoids loading duplicate `1.2 GB` reranker weights during CLI ingestion—keeping `gemma4:12b-16k` and `embeddinggemma-2:latest` simultaneously co-resident on 16 GB GPUs (`OLLAMA_KEEP_ALIVE="1h"`).

---

## 2. Domain Library Layout (`data/<domain>/<manual>/`)

```text
ai-researcher/data/
├── web-cms/          # CMS, image optimization, payments & edge DBs (Strapi, Sanity, Astro, ImageKit, PayPal, Turso)
├── adk-cli/          # Google ADK & CLI framework manuals
└── 3d-modeling/      # Unreal Engine, Blender, Three.js & A-Frame manuals
```

* **Zero Cross-Domain Leakage:** Creating any new `data/<new-domain>/` folder automatically provisions isolated `<new_domain>` and `<new_domain>__memory` graphs in FalkorDB while sharing one GPU reranker (~1.1 GB VRAM) and Redis connection pool.
* **Chunk Size:** `max_chunk_size = 1,000 characters` (~150–250 words / ~250 tokens), split on paragraph boundaries (`\n\n`).
* **Project Awareness Without Graph Bloat:** Pass `--project-path` (CLI) or `project_path` / `save_report_path` (MCP) to inspect an ongoing project's E2E test outputs (`test-results/`, `playwright-report/`, `docs/project_notes/`) read-only and write Markdown analysis reports to `<project_path>/docs/research_reports/` without ingesting raw project source code into FalkorDB.

---

## 3. CLI Workflow Scripts (`scripts/`)

```bash
# List all domains, manual subfolders, ingested chunk counts, and saved memory counts (<1s):
uv run python scripts/append_manual_and_ask.py --list

# First manual ingestion in a domain + Q&A:
uv run python scripts/first_ingest_and_ask.py data/web-cms/Paypal-SDK-REST-API

# Append additional manuals into a domain (never resets vectors or memories):
uv run python scripts/append_manual_and_ask.py data/web-cms/turso-database/agent-guides
uv run python scripts/append_manual_and_ask.py -d adk-cli data/adk-cli/adk-docs

# Ask questions anytime (supports --mode terminal | mcp | web | all):
uv run python scripts/ask.py -d web-cms --mode all -q "Compare how PayPal and ImageKit handle authentication"

# Inspect recorded E2E bugs, root-cause theories, and YES/NO fix outcomes in a domain:
uv run python scripts/ask.py -d web-cms --memories
```

---

## 4. MCP Tools Exposed (`app/mcp_server.py`)

| Tool | Description |
| :--- | :--- |
| `list_domains()` | Instant (<1s) summary of all domains, graph names, chunk progress, and memory counts. |
| `list_ingested_manuals(domain=None)` | Instant (<1s) per-manual table (`Files`, `Total Chunks`, `Ingested in DB`). |
| `list_domain_memories(domain=None, limit=15)` | Lists recorded bugs, root-cause theories, code edits, and `YES`/`NO` fix statuses in `<domain_slug>__memory`. |
| `record_engineering_experience(...)` | Records an E2E bug, root-cause theory, code edit, and `fixed` (`"yes"` \| `"no"` \| `"pending"`) into `<domain_slug>__memory`. |
| `trigger_ingestion(domain, manual=None)` | Appends manuals from `data/<domain>/<manual>` into `<domain_slug>` (`skip_existing=True`). |
| `ask_researcher(query, domain=None, project_path=None, save_report_path=None)` | Queries `<domain_slug>` + `<domain_slug>__memory`, optionally reads E2E artifacts / saves Markdown reports in `project_path`, and deterministically logs background Q&A memory. |
