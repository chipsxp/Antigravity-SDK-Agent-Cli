# AI Researcher (Local Graphiti MCP Server)

> [!IMPORTANT]
> **New to Python, Docker, Ollama, or MCP?**
> Read our **[Step-by-Step Novice Getting Started Guide (`GETTING_STARTED_GUIDE.md`)](GETTING_STARTED_GUIDE.md)** for a complete, beginner-friendly walkthrough from installation to incremental folder ingestion and asking your first question.

The **AI Researcher** is a 100% local Model Context Protocol (MCP) server and agent built on **Google ADK**, **Zep Graphiti**, and **FalkorDB** (with **Neo4j Community Edition** as an optional fallback). It ingests technical books, manuals, and SDK documentation into a temporal knowledge graph using local **Ollama** inference (`gemma4:12b` + `embeddinggemma-2:latest`) and GPU cross-encoder reranking (`BAAI/bge-reranker`), exposing graph-backed retrieval to the browser (ADK Web UI), terminal, and IDE coding agents.

> **License:** Licensed under the **MIT License** (see [`LICENSE`](LICENSE) and [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)). All Google Cloud / Vertex AI dependencies and cloud auth loops are disabled during local execution so the stack runs entirely offline without cloud credentials.

---

## 1. Prerequisites & Environment Setup

* **Runtime Dependencies:** Python `>=3.12` (managed via [`uv`](https://docs.astral.sh/uv/)), Docker Compose, and [Ollama](https://ollama.com/).
* **Required Local Models:**
  ```bash
  ollama pull gemma4:12b
  ollama pull embeddinggemma-2:latest
  ```

Clone the repository and sync the locked virtual environment (`pyproject.toml` + `uv.lock`):

```bash
git clone <repository_url>
cd ai-researcher

# Create .venv and install pinned dependencies (including CUDA torch wheel index)
uv sync
```

---

## 2. Starting the Graph Database

Start the default **FalkorDB** container (Redis protocol on `127.0.0.1:6379`, Web UI on `http://localhost:3000`):

```bash
docker compose up -d
```

*(Optional Fallback)* To run **Neo4j Community Edition 5.26** (`bolt://localhost:7687`) instead of FalkorDB, use the `neo4j` Compose profile and set `GRAPH_BACKEND="neo4j"` in `.env`:

```bash
docker compose --profile neo4j up -d neo4j
```

---

## 3. Environment Configuration (`.env`)

Copy `.env.example` to `.env` in the `ai-researcher/` root:

```env
# Graph Backend ('falkordb' by default, or 'neo4j')
GRAPH_BACKEND="falkordb"
FALKORDB_HOST="localhost"
FALKORDB_PORT="6379"

# Local Inference (Ollama / OpenAI-compatible v1 endpoint)
LOCAL_LLM_BASE_URL="http://localhost:11434/v1"
LOCAL_LLM_API_KEY="ollama"
LOCAL_LLM_MODEL="gemma4:12b"
LOCAL_EMBEDDING_MODEL="embeddinggemma-2:latest"
LOCAL_LLM_MAX_TOKENS="16384"
LOCAL_LLM_REASONING_EFFORT="none"
EMBEDDING_DIM="768"

# Single-GPU Ollama Concurrency Tuning
INGEST_CONCURRENCY="1"
SEMAPHORE_LIMIT="2"
```

---

## 4. Document Library (`data/`), Chunking, & Incremental Scripts

The **`data/`** directory at `ai-researcher/data/` is the designated root folder for all technical books, manuals, and reference documentation (`.md` and `.txt` files), organized into topic subfolders.

* **Chunk Size:** [`simple_markdown_chunker`](app/ingestion.py) groups paragraphs separated by `\n\n` up to **`max_chunk_size = 1,000 characters`** (~150–250 words or ~250 tokens). Single paragraphs/tables exceeding 1,000 characters are kept intact as a single chunk.
* **Additive (Append-Only) & Idempotent:** Ingestion never resets the vector/graph database or past experiences in `ZepMemoryStore`. Running ingestion on a subfolder appends new episodes into FalkorDB and automatically skips chunks whose episode names (`doc_<rel_path>_<idx>`) already exist in the graph.

### Three Workflow Scripts (`scripts/`)

1. **[`scripts/first_ingest_and_ask.py`](scripts/first_ingest_and_ask.py) — Start Your Very First Ingest & Ask Questions:**
   ```bash
   # Interactive folder picker + Q&A loop:
   uv run python scripts/first_ingest_and_ask.py

   # Or pass your first manual folder directly:
   uv run python scripts/first_ingest_and_ask.py data/Paypal-SDK-REST-API --mode all -q "What PayPal components handle card entry?"
   ```
2. **[`scripts/append_manual_and_ask.py`](scripts/append_manual_and_ask.py) — Append 2nd, 3rd, and Future Manuals & Ask Questions:**
   ```bash
   # View folder ingestion status table:
   uv run python scripts/append_manual_and_ask.py --list

   # Interactive folder picker (appends to existing graph & opens Q&A):
   uv run python scripts/append_manual_and_ask.py

   # Or pass a specific manual folder / subfolder to append:
   uv run python scripts/append_manual_and_ask.py data/Imagekit-Plugin
   ```
3. **[`scripts/ask.py`](scripts/ask.py) — Ask Questions Anytime Without Ingesting:**
   ```bash
   # Interactive terminal Q&A loop:
   uv run python scripts/ask.py

   # One-shot question (supports --mode terminal | mcp | web | all):
   uv run python scripts/ask.py --mode all "How do I configure the ImageKit plugin in Strapi?"
   ```

---

## 5. Three Ways to Interact With the AI Researcher

### Method 1: Google ADK Web Interface (`uv run adk web` or `--mode web`)
Launch the built-in Google ADK Developer Web UI from `ai-researcher/`:
```bash
uv run adk web
```
Open **http://localhost:8000**, select **`app`** from the top-left dropdown, and ask questions in the browser.

### Method 2: Terminal CLI (`scripts/ask.py` or `--mode terminal`)
```bash
uv run python scripts/ask.py "Which database does Graphiti use for storage?"
```

### Method 3: Antigravity IDE MCP Server Integration (`mcp_config.json` or `--mode mcp`)
Add `"ai-researcher"` to `~/.gemini/config/mcp_config.json` (`C:\Users\<user>\.gemini\config\mcp_config.json` on Windows):

```json
{
  "mcpServers": {
    "ai-researcher": {
      "command": "uv",
      "args": [
        "--directory",
        "C:/absolute/path/to/ai-researcher",
        "run",
        "--env-file",
        ".env",
        "python",
        "-m",
        "app.mcp_server"
      ]
    }
  }
}
```
