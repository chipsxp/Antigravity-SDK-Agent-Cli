# Getting Started Guide: Step-by-Step Setup for Beginners

Welcome! This guide walks you through setting up and using **AI Researcher** from scratch on your computer—even if you have never set up a local AI knowledge graph or Model Context Protocol (MCP) server before.

---

## What Does AI Researcher Do?

AI Researcher reads your technical books, manuals, and documentation (stored in the `data/` folder), builds a local **Knowledge Graph** on your computer using **FalkorDB** and **Ollama**, and lets you ask deep technical questions about them—either in a web browser, in your terminal, or directly inside your code editor.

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
# 1. The main reasoning & knowledge-extraction model
ollama pull gemma4:12b

# 2. The text-embedding model (768 dimensions)
ollama pull embeddinggemma-2:latest
```

---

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

The default values in `.env` are already pre-configured for local **FalkorDB** and **Ollama**:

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

* This starts **FalkorDB** in the background on port `6379` (with a visual web UI available at http://localhost:3000).
* Initialize the database indices once by running:
  ```powershell
  uv run python scripts/init_graph_schema.py
  ```

---

## Step 6: Organize & Ingest Your Manuals One Folder at a Time

The **`data/`** folder inside `ai-researcher` is the designated library for all technical books, manuals, and documentation (`.md` and `.txt` files) that you want the AI Researcher to learn.

### Organizing With Subfolders
You can organize your books and manuals into **subfolders** inside `data/` labeled by topic, category, or book type:

```text
ai-researcher/
└── data/
    ├── Paypal-SDK-REST-API/
    ├── Imagekit-Plugin/
    ├── turso-database/
    ├── Full-Strapi-LLM/
    ├── Astro-Cloudinary/
    └── Sanity-LLMS/
```

### What Is 1 "Chunk"?
When AI Researcher reads a manual, [`simple_markdown_chunker`](app/ingestion.py) splits the text by paragraph breaks (`\n\n`) and groups consecutive paragraphs up to **`max_chunk_size = 1,000 characters`**:
* **1 chunk ≈ up to 1,000 characters** (roughly **150–250 words**, **~250 tokens**, or **about half a printed page**).
* If a single table or code block without blank lines is longer than 1,000 characters, it stays together as one chunk so tables and code blocks are never cut in half.

> [!IMPORTANT]
> **Additive (Append-Only) Ingestion — Never Resets Your Database or Memory:**
> Every script below **appends** new manuals to your existing FalkorDB database without ever wiping your vector/graph store or past agent experiences. If a chunk is already in the database, it is automatically skipped. Every question you ask is also saved as a **past experience** in Graphiti episodic memory.

---

### The 3 Scripts for Your Workflow

We provide three dedicated scripts in `scripts/` that match each stage of building and querying your library:

#### 1. Your Very First Ingest + Q&A: [`scripts/first_ingest_and_ask.py`](scripts/first_ingest_and_ask.py)
Use this script when starting with your **first manual folder**. It initializes the database schema, ingests that first folder while showing live `[1/N]` progress, and immediately opens a Q&A session (or answers a question passed with `-q`):

```powershell
# Interactive mode: lists folders in data/, lets you pick your first folder by number, ingests it, and opens Q&A:
uv run python scripts/first_ingest_and_ask.py

# Or specify your first folder directly and enter interactive Q&A after ingestion:
uv run python scripts/first_ingest_and_ask.py data/Paypal-SDK-REST-API

# Or specify your first folder + an immediate test question across all 3 interfaces (terminal, mcp, web):
uv run python scripts/first_ingest_and_ask.py data/Paypal-SDK-REST-API --mode all -q "What PayPal components handle card entry?"
```

#### 2. Appending Your 2nd, 3rd, and Future Manuals + Q&A: [`scripts/append_manual_and_ask.py`](scripts/append_manual_and_ask.py)
Use this script whenever you want to **append another manual folder** onto your existing database and ask questions about the newly added manual (while keeping all previous manuals and past experiences intact):

```powershell
# Check which folders are already in FalkorDB vs. waiting to be appended:
uv run python scripts/append_manual_and_ask.py --list

# Interactive mode: shows the status table, lets you pick the next folder by number, appends it, and opens Q&A:
uv run python scripts/append_manual_and_ask.py

# Or pass the next folder (or nested subfolder) to append directly:
uv run python scripts/append_manual_and_ask.py data/Imagekit-Plugin

# Or append a folder and immediately test a question across all 3 interfaces:
uv run python scripts/append_manual_and_ask.py data/turso-database/agent-guides --mode all -q "How does Turso handle MVCC?"
```

#### 3. Asking More Questions Anytime (Without Ingesting): [`scripts/ask.py`](scripts/ask.py)
Once your manuals are in the database, use [`scripts/ask.py`](scripts/ask.py) anytime you just want to ask questions and continue building up the agent's episodic memory:

```powershell
# Interactive multi-turn Q&A loop in the terminal:
uv run python scripts/ask.py

# Ask a single question in the terminal:
uv run python scripts/ask.py "How do I configure the ImageKit plugin in Strapi?"

# Test a question across all 3 interfaces (Terminal CLI, MCP Server, and ADK Web API):
uv run python scripts/ask.py --mode all "What PayPal APIs handle payment orders and capture?"
```

---

## Step 7: Three Ways to Interact With AI Researcher

You can interact with your knowledge graph in **three different ways**:

### Way 1: Google ADK Web Interface (Chat in Your Web Browser)
Launch the built-in Google ADK Web UI from inside the `ai-researcher` folder:

```powershell
uv run adk web
```

1. Open your web browser and go to **http://localhost:8000**.
2. In the top-left dropdown menu, select **`app`**.
3. Type your question in the chat box at the bottom and press **Enter**!
   * *Bonus:* Click on the tool calls (`recall_past_experience`, `query_library_framework`, `record_solution_outcome`) in the side panel to inspect the live knowledge graph results.
   * *CLI Test for Web Mode:* `uv run python scripts/ask.py --mode web "Your question here"`

### Way 2: Terminal CLI (`scripts/ask.py`)
Ask questions directly in your terminal (one-shot or interactive loop):

```powershell
# Interactive Q&A loop:
uv run python scripts/ask.py

# One-shot question:
uv run python scripts/ask.py "Your question here"
```

### Way 3: Inside Antigravity IDE (MCP Server Integration)
Connect AI Researcher directly to **Antigravity IDE** so your coding assistant can consult your ingested manuals while writing code:

1. Open your global Antigravity IDE MCP configuration file at:
   * **Windows:** `C:\Users\<YourUsername>\.gemini\config\mcp_config.json`
   * **macOS / Linux:** `~/.gemini/config/mcp_config.json`
2. Ensure `"ai-researcher"` is listed under `"mcpServers"` (replace the `--directory` path with your actual folder path, using forward slashes `/`):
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
3. Restart Antigravity IDE and check **Additional Options (...) > MCP Servers** to see `ai-researcher` (`ask_researcher` and `trigger_ingestion` tools).
   * *CLI Test for MCP Mode:* `uv run python scripts/ask.py --mode mcp "Your question here"`

---

## Troubleshooting Tips for Beginners

* **"Connection refused" on port 6379:** Make sure Docker Desktop is open and `ai-researcher-falkordb` shows as **Running** (or run `docker compose up -d`).
* **"Connection refused" on port 11434:** Make sure the **Ollama** app is running in your system tray and that you ran `ollama pull gemma4:12b` and `ollama pull embeddinggemma-2:latest`.
* **Updating packages or containers later:**
  * To update the Docker database image: `docker compose pull` followed by `docker compose up -d`
  * To update Python packages: `uv lock --upgrade` followed by `uv sync`
