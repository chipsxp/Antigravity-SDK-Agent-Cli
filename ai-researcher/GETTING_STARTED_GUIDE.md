# Getting Started Guide: Step-by-Step Setup for Beginners

Welcome! This guide walks you through setting up and using **AI Researcher** from scratch on your computer—even if you have never set up a local AI knowledge graph or Model Context Protocol (MCP) server before.

---

## What Does AI Researcher Do?

AI Researcher reads your technical books, manuals, and documentation (organized by **domain field** inside `data/<domain>/<manual>/`), builds **strictly isolated local Knowledge Graphs** on your computer using **FalkorDB** and **Ollama**, and lets you ask deep technical questions, inspect ongoing project E2E test results, save Markdown reports, and record proven bug fixes—either in a web browser, in your terminal, or directly inside your code editor.

Everything runs **100% locally** on your machine. No cloud accounts or paid API keys are required.

---

## Step 1: Install the 3 Required Tools

Before starting, make sure these three free tools are installed and running on your computer:

1. **Docker Desktop** (runs the local graph database)
   * Download & install from: https://www.docker.com/products/docker-desktop/
   * Open **Docker Desktop** after installing and wait until the bottom-left status bar says **Engine running**.
2. **Ollama** (runs the local AI models on your computer)
   * Download & install from: https://ollama.com/download
3. **`uv`** (manages Python and all required Python packages automatically)
   * **Windows (PowerShell):**
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
   * **macOS / Linux:**
     ```bash
     curl -LsSf https://astral.sh/uv/install.sh | sh
     ```
   * *(Close and reopen your terminal after installing `uv`.)*

---

## Step 2: Download the Local AI Models in Ollama

Open a terminal (PowerShell on Windows, or Terminal on macOS/Linux) and download the two AI models used by AI Researcher:

```powershell
# 1. The primary reasoning, high-accuracy extraction, & research synthesis model
ollama pull gemma4:12b

# 2. Create the zero-copy 16K-context alias (0 extra disk space; keeps LLM + embedder co-resident in 16 GB GPUs)
ollama create gemma4:12b-16k -f Modelfile.gemma4-16k

# 3. The text-embedding model (768 dimensions)
ollama pull embeddinggemma-2:latest
```

---

> [!WARNING]
> **Which Python?** Ingestion must run on `ai-researcher/.venv` (Python 3.12 / `graphiti-core 0.31.2`). The repo-root `.venv` (Python 3.14) has **no** `graphiti_core`. Use `uv run python ...` from `ai-researcher/`, or `.` + `.venv` ... (the ai-researcher venv python). Full details: `docs/INGESTION_RUNBOOK.md`.
## Step 3: Set Up the Project Folder & Python Packages

1. Unzip or clone the `ai-researcher` folder onto your computer.
2. Open your terminal and navigate into the `ai-researcher` folder:
   ```powershell
   cd path/to/ai-researcher
   ```
3. Run `uv sync` to automatically create the Python virtual environment (`.venv`) and install all pinned packages listed in `pyproject.toml` and `uv.lock`:
   ```powershell
   uv sync
   ```

---

## Step 4: Create Your `.env` Configuration File

Copy the example configuration file `.env.example` to a new file named `.env`:

* **Windows (PowerShell):**
  ```powershell
  Copy-Item .env.example .env
  ```
* **macOS / Linux:**
  ```bash
  cp .env.example .env
  ```

The default values in `.env` are pre-configured for local **FalkorDB**, **1-hour warm Ollama retention (`OLLAMA_KEEP_ALIVE="1h"`)**, and **offline reranker startup (`HF_HUB_OFFLINE="1"`)**:

```env
GRAPH_BACKEND="falkordb"
FALKORDB_HOST="localhost"
FALKORDB_PORT="6379"

LOCAL_LLM_BASE_URL="http://localhost:11434/v1"
LOCAL_LLM_API_KEY="ollama"
LOCAL_LLM_MODEL="gemma4:12b"
LOCAL_EMBEDDING_MODEL="embeddinggemma-2:latest"
LOCAL_LLM_MAX_TOKENS="16384"
LOCAL_LLM_REASONING_EFFORT="none"
OLLAMA_KEEP_ALIVE="1h"
HF_HUB_OFFLINE="1"

DEFAULT_DOMAIN="web-cms"
PROJECT_ROOT=""

INGEST_CONCURRENCY="1"
SEMAPHORE_LIMIT="2"
EMBEDDING_DIM="768"
```

---

## Step 5: Start the Local Graph Database (FalkorDB)

With **Docker Desktop** running, start the FalkorDB container from inside the `ai-researcher` directory:

```powershell
docker compose up -d
```

* This starts **FalkorDB** in the background on port `6379` (with a visual web UI available at http://localhost:3000 where each domain and memory graph appears in the graph selector!).

---

## Step 6: Organize Manuals by Domain Field (`data/<domain>/<manual>/`)

To prevent unrelated technical fields from mixing in vector search or experience memory, `data/` is organized into **Domain Libraries**:

```text
ai-researcher/
└── data/
    ├── web-cms/                  # Graph: web_cms  | Memory: web_cms__memory
    │   ├── Paypal-SDK-REST-API/
    │   ├── Imagekit-Plugin/
    │   ├── turso-database/
    │   ├── Full-Strapi-LLM/
    │   ├── Astro-Cloudinary/
    │   └── Sanity-LLMS/
    ├── adk-cli/                  # Graph: adk_cli  | Memory: adk_cli__memory
    │   └── (drop Google ADK & CLI manuals here)
    └── 3d-modeling/              # Graph: 3d_modeling | Memory: 3d_modeling__memory
        └── (drop Unreal, Blender, Three.js, A-Frame manuals here)
```

* **Adding a new field later:** Simply create a new folder under `data/` (for example, `data/pi-langchain/`) and drop manual subfolders inside it. AI Researcher automatically gives it its own isolated manual graph (`pi_langchain`) and isolated experience memory graph (`pi_langchain__memory`).
* **What Is 1 "Chunk"?** [`simple_markdown_chunker`](app/ingestion.py) groups consecutive paragraphs (`\n\n`) up to **`max_chunk_size = 1,000 characters`** (~150–250 words / ~250 tokens / half a printed page). Tables and code blocks without blank lines stay intact.

> [!IMPORTANT]
> **Double Isolation & Append-Only Safety:**
> 1. **Manuals never reset:** Every ingestion script appends only new chunks and skips already-ingested chunks.
> 2. **Experiences stay isolated per field:** Each field stores bugs detected (including after E2E runs), root-cause theories, code edits, and `YES` / `NO` fix outcomes inside `<domain_slug>__memory`—never leaking into other fields.

---

### The 3 Scripts for Your Workflow

#### 1. Your First Ingest in a Domain + Q&A: [`scripts/first_ingest_and_ask.py`](scripts/first_ingest_and_ask.py)
```powershell
# List all domain libraries, manual folders, chunk progress, and memory counts:
uv run python scripts/first_ingest_and_ask.py --list

# Ingest your first manual folder (domain is auto-detected from the path, or pass -d <domain>):
uv run python scripts/first_ingest_and_ask.py data/web-cms/Paypal-SDK-REST-API

# Or ingest into adk-cli / 3d-modeling + test across Terminal, MCP, and ADK Web:
uv run python scripts/first_ingest_and_ask.py -d adk-cli data/adk-cli/adk-docs --mode all -q "How do ADK agents register tools?"
```

#### 2. Appending 2nd, 3rd, and Future Manuals + Q&A: [`scripts/append_manual_and_ask.py`](scripts/append_manual_and_ask.py)
```powershell
# View ingestion status across all domains (or a single domain with -d web-cms):
uv run python scripts/append_manual_and_ask.py --list

# Append another manual folder into web-cms:
uv run python scripts/append_manual_and_ask.py data/web-cms/turso-database/agent-guides
```

#### 3. Asking Questions & Reviewing Domain Memories Anytime: [`scripts/ask.py`](scripts/ask.py)
```powershell
# Interactive Q&A loop in a specific domain (defaults to DEFAULT_DOMAIN="web-cms"):
uv run python scripts/ask.py -d web-cms

# One-shot question across all 3 interfaces:
uv run python scripts/ask.py -d web-cms --mode all -q "How do I configure the ImageKit plugin in Strapi?"

# Inspect E2E logs of an ongoing project and save a Markdown report directly into that project:
uv run python scripts/ask.py -d web-cms --project-path "C:/path/to/my-app" --save-report "e2e_auth_report.md" -q "Analyze test-results and compare PayPal vs ImageKit CSP rules"

# View recorded bugs, root-cause theories, and YES/NO fix outcomes in a domain's memory:
uv run python scripts/ask.py -d web-cms --memories
```

---

## Step 7: Three Ways to Interact With AI Researcher

### Way 1: Google ADK Web Interface (`uv run adk web`)
```powershell
uv run adk web
```
Open **http://localhost:8000**, select **`app`**, and chat in your browser. You can even tell the agent *"Switch to the `3d-modeling` domain"* mid-chat via its `switch_domain` tool.

### Way 2: Terminal CLI (`scripts/ask.py`)
```powershell
uv run python scripts/ask.py -d web-cms -q "Your question here"
```

### Way 3: Inside Antigravity IDE (MCP Server Integration)
Add `"ai-researcher"` to `C:\Users\<YourUsername>\.gemini\config\mcp_config.json` (`~/.gemini/config/mcp_config.json` on macOS/Linux):

```json
{
  "mcpServers": {
    "ai-researcher": {
      "command": "uv",
      "args": [
        "--directory",
        "C:/Users/manag/GitRepo/agy-agent-cli/Antigravity-SDK-Agent-Cli/ai-researcher",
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

Once connected, Antigravity IDE gets **6 MCP tools**:
* `list_domains` — Instant (<1s) overview of all domains, chunk counts, and memory counts.
* `list_ingested_manuals` — Instant (<1s) manual-by-manual progress table.
* `list_domain_memories` — View recorded E2E bugs, root-cause theories, and `YES`/`NO` fix outcomes.
* `record_engineering_experience` — Log E2E bugs detected, root-cause theories, code edits, and `fixed="yes"|"no"|"pending"` while debugging.
* `trigger_ingestion` — Append manuals into a target domain.
* `ask_researcher` — Query a domain's manuals + memories, inspect `project_path` E2E results, and write Markdown reports.
