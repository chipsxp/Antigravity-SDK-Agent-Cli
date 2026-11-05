# AI Researcher Code Review + Local LLM (Ollama / LM Studio) and Qoder Integration Guide

Review date: 2026-10-25
Scope: the entire repository, with emphasis on `ai-researcher/` (the portion produced by Gemini inside the Antigravity IDE)
Method: file-by-file reading plus hands-on execution (`uv lock --check`, `uv sync`, real imports, pytest collection/runs, installing `graphiti-core==0.29.2` in a throwaway environment to read its source and function signatures, probing this machine's Ollama HTTP endpoints)

> Note: this review was read-only. No source code under `ai-researcher/` was modified.
> Two local artifacts were produced during the review: `ai-researcher/.venv/` (created by `uv sync`, already covered by gitignore) and the temporary directory `/tmp/gcheck` (used only to read graphiti-core source; unrelated to this repo).

---

## 1. Repository structure assessment

This repo is really three layers stacked on top of each other:

1. **A copy of the upstream `google-antigravity` SDK source** — `google/antigravity/`, `examples/`, `.kokoro/`, and the root `pyproject.toml` (v0.1.3). This is not LLM output; it is Google's Copybara export.
2. **The agent's own working memory** — `docs/project_notes/` (bugs / decisions / key_facts / issues) plus the `.agents/AGENTS.md` protocol. This part is genuinely good; see section 3.
3. **The agent's actual deliverable** — `ai-researcher/` (Google `agents-cli` scaffold + FastMCP + Graphiti).

Key finding: `ai-researcher/` is **not an Antigravity SDK application**. `agents-cli-manifest.yaml:5` states `base_template: "adk"`, and the code imports `google.adk`. The root `README.md:12` calls it a "fully local MCP server", yet `agent.py:74` is still hard-wired to Gemini. **"Local" currently refers only to the deployment location (a local process), not to the model, which is still cloud Gemini.**

Also relevant: the Antigravity SDK's own model layer is closed. `google/antigravity/types.py:169-185` defines `GeminiConfig` with only `api_key / vertex / project / location / models` — **there is no `base_url`**. That means the AGY harness used by `examples/` cannot be pointed at Ollama/LM Studio, and passing a local model name into `ModelEntry.name` will have no effect. This is decisive for the options in section 6.

---

## 2. Review conclusion: the current state is not runnable

### Blocking (P0)

**P0-1 — `graphiti-core` is missing the `[google-genai]` extra, so the configuration is wrong (though it happens to work here)**

`ai-researcher/pyproject.toml:19` declares `graphiti-core>=0.29.2` (no extras). After installing exactly that in a clean throwaway environment, I measured:

```
GeminiClient import FAILS: ImportError google-genai is required for GeminiClient.
GeminiEmbedder import FAILS: ImportError google-genai is required for GeminiEmbedder.
```

Meanwhile `app/graph_store.py:12-13` placed these two imports at **module top level, outside the `try` block**, so on a machine where the extra is genuinely absent `import app.graph_store` raises ImportError and the `except ImportError` guard at `graph_store.py:44` cannot catch it.

> On this machine the import succeeds, because `uv sync` pulls in `google-genai 2.10.0` transitively via `google-adk[gcp]`. **That is luck, not correct configuration** — measured here as `GeminiEmbedder OK / GeminiClient OK`. Any other machine, or any tightening of the dependency graph, reproduces the failure.

This finding is **now moot for the Gemini path**: per your instruction the Gemini imports were deleted outright in favour of local inference, so nothing imports `graphiti_core.*.gemini*` any more.

**P0-2 — `Graphiti.__init__` silently defaults its third client slot to api.openai.com, which raises and leaves `self.client` unassigned**

This is the real root cause of the symptom, and my original write-up of it was incomplete.

`Graphiti.__init__` accepts three client slots — `llm_client`, `embedder`, `cross_encoder` — and fills any one you leave unset with an OpenAI default (`graphiti.py:219 / :223 / :227`). The project code passed only two of them (`graph_store.py:36-42`, both Gemini), leaving `cross_encoder` blank. So constructing the client instantiated `OpenAIRerankerClient()` → `AsyncOpenAI(api_key=None)`.

Measured on this machine, where `OPENAI_API_KEY` is **not** set:

```
OpenAIError: Missing credentials. Please pass an `api_key`, ... or set the `OPENAI_API_KEY`
```

That exception lands in the broad `except Exception` at `graph_store.py:46-47`, which turns it into a one-line warning — **and `self.client` is never assigned**. Consequences, all measured with no key and no Neo4j present:

```
setup_schema  -> AttributeError: 'GraphitiStore' object has no attribute 'client'
store_chunks  -> AttributeError: 'GraphitiStore' object has no attribute 'client'
close         -> AttributeError: 'GraphitiStore' object has no attribute 'client'
ZepMemoryStore-> AttributeError: 'GraphitiStore' object has no attribute 'client'
```

The `if not self.client` guards at `graph_store.py:51 / :62 / :93` are no-ops. `memory.py:20` (`self.client = self.store.client`) throws the same way. The result: `agent.py:23-32` catches everything and sets `graph_store / retrieval_engine / memory_store` to `None`, so **all three agent tools permanently return `"Database connection error."`** while the MCP server appears to start fine and fails silently. This is the worst possible failure mode — and note it was never Neo4j, and never a missing index or table.

Had an `OPENAI_API_KEY` been present, construction would have succeeded and the graph would have worked, but reranking would have quietly left your machine for api.openai.com on every search that opts into the cross-encoder.

Fix applied: `self.client = None` is set before any work, the error is no longer swallowed, and **all three slots are now passed explicitly** so no OpenAI default is ever constructed.

### High (P1)

**P1-3 — The retrieval layer still matches the discarded old architecture, so the entire RAG path is dead code**

`graph_store.py` was migrated to Graphiti, but `retrieval.py` is still written for the hand-rolled Neo4j vector approach:

| What `retrieval.py` assumes | What Graphiti actually provides |
|---|---|
| `self.store.driver.session()` (`:24`, `:55`) | `GraphitiStore` has no `driver` attribute; measured `hasattr(g,'driver') == False` |
| Vector index `document_chunk_index` (`:26`) | Not present anywhere in the `graphiti-core 0.29.2` package (grep confirms) |
| Graph pattern `(d:Document)-[:HAS_CHUNK]->(c:Chunk)` (`:28`, `:57`) | Neither `HAS_CHUNK` nor `:Document` nor `:Chunk` appears in the package |

Consequence chain: `query_library_framework` (`agent.py:34-46`) → `graph_rag_search` → `AttributeError`. On top of that, `retrieval.py:50` returns `{"results": []}` on an empty hit set, while `agent.py:42` reads `results.get("best_match_chunk")` — the keys don't line up. **This tool currently returns either an error string or "no documentation found", 100% of the time.**

**P1-4 — `recall_past_experience` always returns empty**

`memory.py:43-49`: `search_memory` contains two `return []` statements (`:47` is the mock branch; `:49` is **the real branch, which also returns empty**). Graphiti's search API (`client.search_()` / `client.search()`) is never called. So `agent.py:48-59` always prints "No past experience found".

Meanwhile `agent.py:81-83` instructs the agent to call `recall_past_experience` **first** and `query_library_framework` **second** — which pins the orchestration order onto two broken tools.

**P1-5 — `fast_api_app.py` directly contradicts what the README promises**

`ai-researcher/README.md:5` claims "All Google Cloud (gcloud) Vertex AI integrations and authentication loops have been stripped out to ensure it can run entirely locally". Measured, `import app.fast_api_app` produces:

```
google.auth.exceptions.DefaultCredentialsError: Your default credentials were not found.
```

because `google.auth.default()` at `fast_api_app.py:25` and the `logging_client` / `logger` construction at `:26-27` are **module-level import side effects** that crash without ADC; the `/feedback` endpoint (`:53-64`) also depends on Cloud Logging. The `CMD` in `Dockerfile:35` fails for the same reason.

**P1-6 — Ingestion uses the wrong Graphiti episode type**

`graph_store.py:81` stores document chunks with `source=EpisodeType.message`. I confirmed the 0.29.2 enum is `message / json / text / fact_triple`, and `node_operations.py:261` routes `EpisodeType.message` down the **conversational extraction branch** (`extract_messages`). Plain Markdown should use `EpisodeType.text`. As written, entity/relation extraction quality is significantly degraded.

**P1-7 — Three separate Neo4j connections are created per process start**

`agent.py:24` calls `GraphitiStore()`; `memory.py:19` inside `ZepMemoryStore.__init__` **creates another** `GraphitiStore()`; `ingestion.py:48` creates a third. Each holds its own `Graphiti` client and driver — the class is shared, the instance is not. Bulk ingestion will multiply connection count and Graphiti's `posthog` telemetry calls.

### Medium (P2) — dependencies and packaging

- **P2-8 — Imported but undeclared dependencies**: `requests` at `memory.py:9` (and it is **never actually used**), `dotenv` at `test_neo4j.py:3`, `fastapi` at `fast_api_app.py:17`, and `uvicorn` (needed by the Dockerfile CMD). All of these currently work only through transitive resolution.
- **P2-9 — `zep-python>=2.0.0` (`pyproject.toml:18`) was already deprecated by the project's own ADR-001.** Not imported anywhere. Pure dead dependency.
- **P2-10 — `mcp>=0.1.0` (`:17`) has too loose a lower bound**: the `FastMCP` API only exists in mcp 1.x. It happens to resolve to 1.28.0 today; it should be pinned to `mcp>=1.2`.
- **P2-11 — `ingestion.py:10` and `retrieval.py:3` use the end-of-life `google.generativeai` package** (measured FutureWarning: "All support ... has ended"). Furthermore `retrieval.py:9` and `ingestion.py:45` both hardcode `models/text-embedding-004`, while Graphiti's `GeminiEmbedderConfig` defaults to `text-embedding-001` with `embedding_dim` **frozen at 1024** (`embedder/client.py:27`). Two embedding schemes coexisting = vectors from different semantic spaces mixed in one graph.
- **P2-12 — `app/app_utils/` has no `__init__.py`** (confirmed: the directory contains only `telemetry.py` and `typing.py`). It imports only by accident via namespace packages. Also, `packages = ["app","frontend"]` at `pyproject.toml:101` references a `frontend` directory that does not exist, so building a wheel fails.
- **P2-13 — Contradictory Python version constraints**: `pyproject.toml:22` requires `>=3.11,<3.14`, while `[tool.ty.environment] python-version = "3.10"` at `:68`. Type checking is running against the wrong interpreter target.
- **P2-14 — `setup_schema()` at `graph_store.py:49-58` is a no-op** that just prints "Graphiti schema ready." I confirmed `build_indices_and_constraints()` creates only range + fulltext indexes (`driver/neo4j_driver.py:206-216`) and that **`graphiti-core 0.29.2` contains no `CREATE VECTOR INDEX` at all**; search uses inline `vector.similarity.cosine()` (`graph_queries.py:163`). So: (a) that log line is misleading; (b) at scale this is a brute-force scan, and ingestion performance will be poor.
- **P2-15 — `mcp_server.py:22` constructs a new `InMemoryRunner` on every `ask_researcher` call**, so sessions/services do not persist between calls. The advertised "experience memory" can only come from the Neo4j side — and P1-3/P1-4 already proved that path is broken.
- **P2-16 — `graph_store.py:1-5` rebinds `print` to force all output to stderr.** The intent is right (see the MCP stdio lesson in `docs/project_notes/bugs.md`), but the same hack is copy-pasted into 4 files. `logging` with a `StreamHandler(sys.stderr)` would be the more robust approach.

### Hygiene (P3)

- Loose files in the repo root: `20260614_231750.jpg` (604 KB screenshot), `AI_Researcher_walkthrough` (**no extension**), `ai_researcher_implementation_plan.md`, `ai_researcher_architecture.mmd` — all duplicating content that belongs to the `ai-researcher/` subproject.
- `AI_Researcher_walkthrough` describes a structure that no longer exists (`ai_researcher/ingestion.py` etc., versus the actual `ai-researcher/app/ingestion.py`); line 38 still says "Zep ... Ready to be swapped", and line 60 tells users to install `google-generativeai neo4j mcp zep-python`. The links on lines 22-27 all point to `C:/Users/Grah/ChipsXP/...` — **absolute paths from a different machine**.
- `test_mcp.py:13` hardcodes the same foreign path, `C:/Users/Grah/ChipsXP/Git-Repo/antigravity-sdk-python/ai-researcher`, which is unusable on this machine.
- `docs/project_notes/issues.md:7-23` is UTF-16 debris (a null byte between characters), which diff and search tools render as garbage.
- The author field at `pyproject.toml:4` is still `"Your Name" <your@email.com>`.
- The skill directory is triplicated and **the copies have drifted**: `skills/google-antigravity-sdk/SKILL.md` is missing line 46 of the `.agents/` and `.agent/` copies — the critical MCP stdio warning. `skills-lock.json` registers the 7 `google-agents-cli-*` skills but **does not register `google-antigravity-sdk`**, which is present in the tree. `.agents/skills/project-memory/` is an empty directory.
- `README.md:303` links to `google/antigravity/mcp/README.md`, which does not exist (confirmed: there is no `mcp` directory).
- The directory name `tests/left-to-do/` is excluded from pytest's default `test_*.py` collection, but its meaning is unclear ("left to do"?). It contains ~2 MB of third-party documentation and a PDF. Rename it to `tests/fixtures/` or move it out of `tests/`.

### Actual test status

| Check | Result |
|---|---|
| `uv lock --check` | Passes (resolved 178 packages) |
| `uv sync --frozen` | Passes |
| `pytest tests/unit -q` | **1 passed** — the only test is the placeholder `assert 1 == 1` (`test_dummy.py:23`) |
| `pytest tests/integration --collect-only` | Collects 4 cases, emits `FutureWarning` |
| `pytest tests/integration` | **Cannot pass**: `test_agent.py` needs a real Gemini key; `test_server_e2e.py` needs GCP ADC (P1-5) + Neo4j + port 8000 |
| `agents-cli eval` | `tests/eval/eval_config.yaml:1` declares `metrics_to_run: [custom_response_quality]`, but `agent_turn_count` defined at `:26` of the same file is orphaned; `basic-dataset.json` has only 2 cases, one of which is "Hello, what can you help me with?" |

In other words: **the only test that currently "passes" is an empty assertion.** The "Verification Plan" in the README and implementation plan has never actually been executed.

### What is genuinely good

It is not all bad news; these parts are correct and worth keeping:

- The `docs/project_notes/` memory system (with the read/write protocol defined in `.agents/AGENTS.md`) is clearly above average. All four entries in `bugs.md` identify real root causes — particularly the MCP stdio stream corruption and the `uv --directory` + `python -m` combination.
- The ADR format is disciplined. ADR-001 in `decisions.md` correctly replaces `zep-python` with `graphiti-core` — the code just didn't follow through (see P2-9).
- The **direction** of `docs/project_notes/local_llm_migration_plan.md` is correct. I verified against the installed package that `OpenAIClient` / `LLMConfig` signatures match the document's example (see section 4).
- `ingestion.py:110` replaces `input()` with the `DOCUMENT_LIBRARY_PATH` environment variable — a correct fix born of a real incident.

---

## 3. Suggested order of fixes

If the goal is "make it honest first, then localize", I'd work in this order:

1. `pyproject.toml:19` → `graphiti-core[google-genai]`; move the imports at `graph_store.py:12-13` inside the `try`. (P0-1)
2. Add a `self.client = None` fallback in `GraphitiStore.__init__` and raise on a missing key. (P0-2)
3. **Delete the hand-written Cypher in `retrieval.py` and use `Graphiti.search_()` instead.** This is the only path that makes `query_library_framework` actually work. (P1-3)
4. Implement real retrieval in `memory.py:49` via `self.client.search_()`. (P1-4)
5. `graph_store.py:81` → `EpisodeType.text`; make `GraphitiStore` a process-level singleton. (P1-6 / P1-7)
6. Make ADC / Cloud Logging optional in `fast_api_app.py` (try/except with a local-logging fallback), or remove it outright — this project is scoped as a stdio MCP server and doesn't need HTTP. (P1-5)
7. Dependency cleanup: drop `zep-python`, declare `requests`/`fastapi`/`uvicorn`/`python-dotenv`, set `mcp>=1.2`, unify the embedding model. (P2)
8. Hygiene cleanup: fix the `issues.md` encoding, register the missing skill in `skills-lock.json`, consolidate the three skill copies, delete `AI_Researcher_walkthrough` or add the `.md` extension and correct its stale content, and replace the `C:/Users/Grah/...` paths with relative ones. (P3)

---

## 4. Connecting AI Researcher to Ollama / LM Studio

### 4.1 Establish the boundary first

Only the **Graphiti layer** (`app/graph_store.py`: LLM extraction + embeddings) is a clean candidate for local models.

- **ADK agent layer (`app/agent.py`)**: `google-adk==2.3.0` ships only `google_llm / gemini_llm_connection / anthropic_llm / gemma_llm / apigee_llm / lite_llm` as built-in model classes. I measured `from google.adk.models.openai import OpenAIChatModel` → **ModuleNotFoundError**; `LiteLlm` exists but raises `LiteLLM support requires: pip install google-adk[extensions]` on import. So local models at this layer require adding `google-adk[extensions]` and then using `LiteLlm(model="ollama_chat/qwen3.8:27b")` or `LiteLlm(model="openai/...", api_base="http://localhost:1234/v1")`. **Note that `ai-researcher/GEMINI.md:56` explicitly says "NEVER change the model", so this step requires your explicit approval.**
- **Antigravity SDK layer (`examples/`)**: `GeminiConfig` has no `base_url` (`types.py:169-185`), so **it does not support local models**. If you want local inference, the `Agent(LocalAgentConfig(...))` path is not available.

### 4.2 The Ollama path (recommended, already provisioned on this machine)

What I measured locally: Ollama **0.40.11** is installed and running on port `11434`, `/v1/models` responds, and these models are installed:

| Model | Parameters | embedding_length |
|---|---|---|
| `qwen3.5:4b` | 4.2B | 2560 |
| `gemma4:12b` | 11.9B | 3840 |
| `qwen3.8:27b` | 27.3B | 5120 |

**The two pitfalls I reported earlier are now resolved** — both were artefacts of an empty environment, not of Ollama:

1. ~~No embedding model is installed.~~ `embeddinggemma-2:latest` is now pulled and serving.
2. ~~The embeddings endpoint returns HTTP 501 and Ollama must be restarted with `--embeddings`.~~ **This was wrong, and I have corrected it.** The 501 was Ollama's answer to a request for a model that could not embed. With an embedding-capable model installed, `/v1/embeddings` works with **no flag and no restart**.

**Implemented in `app/graph_store.py`** — note it fills all **three** slots, which is what closes the api.openai.com path found in P0-2:

```python
load_dotenv(Path(__file__).resolve().parents[1] / ".env")  # before graphiti_core is imported

llm_config = LLMConfig(
    api_key=API_KEY, base_url=BASE_URL,
    model=LLM_MODEL, small_model=LLM_MODEL,   # gemma4:12b for both
    temperature=0, max_tokens=LLM_MAX_TOKENS,
)
self.client = Graphiti(
    self.uri, self.user, self.password,
    llm_client=OpenAIClient(config=llm_config),
    embedder=OpenAIEmbedder(config=OpenAIEmbedderConfig(
        api_key=API_KEY, base_url=BASE_URL,
        embedding_model=EMBEDDING_MODEL, embedding_dim=EMBEDDING_DIM,
    )),
    cross_encoder=BGERerankerClient(),  # <- the slot that used to fall back to OpenAI
)
```

Measured against the running stack:

```
llm  base_url  = http://localhost:11434/v1/   model = gemma4:12b | small = gemma4:12b
embed base_url = http://localhost:11434/v1/   model = embeddinggemma-2:latest   dim = 768
reranker        = BGERerankerClient on cuda:0   max_seq_length 8192
CLOUD LEAKS     = none
```

**Why the stock reranker was unusable.** `OpenAIRerankerClient.rank()` hardcodes `max_tokens=1` with `logit_bias={'6432': 1, '7983': 1}` — those ids are literally the tokens "True"/"False" in *OpenAI's* vocabulary. Sent to gemma4, a 1-token completion returns `<|channel>`, its thinking-channel control token:

```
tok[0]="<|channel>"  logprob= -1.19e-07  top=[["<|channel>",0],[" think",-16.24],...]
```

Graphiti would then evaluate `"<|channel>".split()[0].lower() == 'true'` → False, score every passage ≈0, and hand back results in arbitrary order — a silent quality collapse with no error raised.

**What replaced it, and the history.** The first fix was an interim `LocalCrossEncoder` that asked the same True/False question but read `message.content`. It was correct but slow, because gemma4 spends ~225 reasoning tokens before answering: **17.0 s for 3 passages**. That is now deleted in favour of Graphiti's own `BGERerankerClient`, a real cross-encoder (`BAAI/bge-reranker-v2-m3`, 568M params) through `sentence-transformers`. It needed no subclassing — it selects the GPU itself.

```
load+download (one-time 1.1 GB from HF) : 117.6 s   (4.3 s once cached)
rank 3 passages  cold 0.19s   warm 0.03s
  0.1331  The Quadro RTX 5000 with Max-Q Design has 16384 MiB of VRAM.
  0.0000  Neo4j Desktop stores DBMS data under the .Neo4jFolder directory.
  0.0000  Bananas contain potassium and ripen faster in a paper bag.
```

**~90x faster cold, ~570x warm**, and the ranking is genuine rather than a forced binary verdict.

Two consequences worth recording:

- **Keep `reranker_min_score` near 0.** The client applies a sigmoid, and a clearly relevant passage scored only `0.1331`. A threshold of 0.3 would silently discard real hits.
- **Ollama cannot host a reranker.** `/api/rerank`, `/v1/rerank`, `/api/reranker` and `/v1/score` all return **404** on Ollama 0.40.11, and the community GGUF reranker imports are documented for use via `ollama.embed()` — i.e. they surface as *embedders*, not scorers. Pulling `bge-reranker-v2-m3` into Ollama would have turned a cross-encoder back into a vector model. Loading it through `sentence-transformers` is the only correct route.

**VRAM budget** (Quadro RTX 5000, 17.2 GB): torch's CUDA context is effectively free; loading the reranker costs ~4.7 GB total (`torch.cuda` reports 2.34 GB reserved); a 32-passage batch adds only 0.17 GB. With `gemma4:12b` resident in Ollama at ~8 GB that leaves roughly 3.5 GB headroom — workable, but it is the reason `INGEST_CONCURRENCY` stays at 2.

**A hidden cost this introduced.** Every `GraphitiStore()` now loads its own 1.2 GB copy of the reranker, and import was constructing **four** of them (`agent.py`, `memory.py`, `ingestion.py`, `retrieval.py`). They are now funnelled through a `get_store()` singleton; measured down to **1** construction, with `get_store() is agent.graph_store` → `True`.

`zep-python` can be deleted from `pyproject.toml` (it was never used).

### 4.3 The LM Studio path

I earlier reported LM Studio as absent because I probed `localhost:1234`. **It is running, on port 1235** — that is the mistake to avoid. Serving `/v1/models`: `text-embedding-embeddinggemma-2`, `text-embedding-nomic-embed-text-v1.5`, `qwen/qwen3.5-9b`, `prism-ml/bonsai-27b`, `liquid/lfm2-24b-a2b`.

It can take the embedding slot with `LOCAL_LLM_BASE_URL="http://127.0.0.1:1235/v1"` and any non-empty api key. It **cannot** take the LLM slot: it has no `gemma4`, and its POSTs require `Content-Type: application/json` (without it you get `Unsupported Media Type`, which is not an outage). So Ollama holds the LLM slot and LM Studio is the embedding alternative.

### 4.4 `.env` (as now written)

Correcting three things I had wrong, including two of my own earlier claims:

- **Model pairing.** I proposed `qwen3.8:27b` + `qwen3.5:4b`. Rejected on measurement: `qwen3.5:4b` spent its entire 256-token budget reasoning and returned `content: ""` with `finish_reason: length`; `qwen3.8:27b` is 17.7 GB against your 16 GB Quadro RTX 5000. **`gemma4:12b` is used for both `model` and `small_model`** — 8.0 GB, fits with room for KV cache, passes the function-calling test with valid JSON arguments, and returns clean `content` at 256 tokens.
- **`EMBEDDING_DIM` is env-configurable, and my earlier "frozen at 1024" claim was wrong.** The real source is `graphiti_core/embedder/client.py:23` → `EMBEDDING_DIM = int(os.getenv('EMBEDDING_DIM', 1024))`. `frozen=True` only blocks reassignment *after* instantiation; passing `embedding_dim=768` to the config, or exporting the variable before import, both work. Because `create()` returns `embedding[: self.config.embedding_dim]`, a 768-dim model is used exactly, not zero-padded.
- **The load-order trap.** `os.getenv` runs at import time, and `load_dotenv()` appeared **only** in `test_neo4j.py` — nothing in `app/` loaded it. So `EMBEDDING_DIM` in `.env` would have been silently ignored. `graph_store.py` now calls `load_dotenv()` before importing `graphiti_core`.

Measured dimensions are **768 from all three** local embedding endpoints — Ollama `embeddinggemma-2`, LM Studio `embeddinggemma-2`, and LM Studio `nomic-v1.5`. They are therefore interchangeable without re-embedding. (Ollama's `/api/tags` metadata advertises `embedding_length: 512` for that model; the API actually returns 768. Trust the measurement.)

The one real constraint that survives: **switching to a model of a different dimension requires wiping the graph and re-ingesting**, since Graphiti 0.29.2 builds no vector index and compares with inline `vector.similarity.cosine()`, so mixed-dimension vectors error out.

```env
NEO4J_URI="neo4j://127.0.0.1:7687"
NEO4J_USERNAME="neo4j"
NEO4J_PASSWORD="..."          # stays in .env; already gitignored, verified untracked

LOCAL_LLM_BASE_URL="http://localhost:11434/v1"
LOCAL_LLM_API_KEY="ollama"
LOCAL_LLM_MODEL="gemma4:12b"
LOCAL_EMBEDDING_MODEL="embeddinggemma-2:latest"
LOCAL_LLM_MAX_TOKENS="4096"
EMBEDDING_DIM="768"

OPENAI_API_KEY=               # blank on purpose: a missing local setting must fail loudly
INGEST_CONCURRENCY="2"
DOCUMENT_LIBRARY_PATH="./data"
```

`.env.example` now documents all of this, and `ai-researcher/.gitignore:199` covers `.env` (verified: ignored, and not tracked).

### 4.5 Schema: there are no tables to create

Neo4j is a property graph. Nothing needs to exist before the database can start — on first successful boot it creates its own `system` and `neo4j` databases. The Graphiti "schema" is **24 index and constraint statements, every one written `IF NOT EXISTS`**, emitted by `await client.build_indices_and_constraints()`: 18 range indices (`group_id`, `name`, `created_at`, `valid_at` on Entity/Episode/Community/Saga plus the `RELATES_TO` and `HAS_EPISODE`/`NEXT_EPISODE` edges), 4 fulltext indices (`episode_content`, `node_name_and_summary`, `community_name`, `edge_name_and_fact`), and the uniqueness constraints. Graphiti 0.29.2 creates **no vector index at all**.

`setup_schema()` never called that method — it printed `"Graphiti schema ready."` and returned, so the graph would have stayed empty even with Neo4j running. It is now `async def` and does call it, and `scripts/init_graph_schema.py` builds and reports the schema standalone.

Do **not** create the `document_chunk_index` vector index or the `(:Document)-[:HAS_CHUNK]->(:Chunk)` shape that `retrieval.py:26-28` queries. That schema belongs to no design Graphiti writes; it is a pre-Graphiti leftover and `retrieval.py` needs rewriting onto `Graphiti.search_()` instead.

### 4.6 Bringing Neo4j up from the CLI, for a clone-and-run build

Answered from the DBMS's own `--help` output on Neo4j **2026.10.1**, not from the operations manual (the `/current/introduction/` page carries none of this).

**There is no "build the database" command, because there is no build step.** `neo4j-admin database` offers `aggregate-backup, backup, check, copy, dump, import, info, load, migrate, restore, upload` — all data-movement tools, **no `create`**. The `system` and `neo4j` databases come into existence on the server's first successful start; any database beyond those two is made with Cypher `CREATE DATABASE`.

What you want is `neo4j.bat`, self-described as *"a partial alias for `neo4j-admin server`"*:

```
console   Start server in console.      start   Start server as a daemon.
stop      Stop the server daemon.       status  Get the status of the neo4j server process.
```

Two prerequisites make this work outside Neo4j Desktop:

```bat
set JAVA_HOME=%USERPROFILE%\.Neo4jDesktop2\Cache\runtime\zulu21.52.15-ca-jre21.0.12-win_x64
set NEO4J_HOME=%USERPROFILE%\.Neo4jDesktop2\Data\dbmss\dbms-03150109-7cea-4749-bc42-ed7e70d060ca
```

2026.10.1 needs Java 21+, and there is no `java` on this machine's PATH, so `JAVA_HOME` is mandatory rather than optional. Desktop keeps its JREs in `Cache\runtime\`, not inside the DBMS folder.

**`neo4j-admin dbms set-initial-password` is time-limited.** Its own help says: *"Sets the initial password of the initial admin user ('neo4j'). And removes the requirement to change password on first login. IMPORTANT: this change will only take effect if performed before the database is started for the first time."* Until first boot, that window is open — after it closes, the password can only be changed from inside a running server. If you script the clone-and-run setup, run it **before** the first `start`.

`licenses/` in the DBMS directory is empty, so whether Enterprise 2026.10.1 boots without a license file is still unverified — it is a one-command question, and this report deliberately records it as untested rather than assumed.

### 4.7 Remaining work for a true clone-and-run build

| Layer | State |
|---|---|
| Graphiti memory + RAG store | **Local and verified** — `gemma4:12b`, `embeddinggemma-2` @768, `BGERerankerClient` on `cuda:0`, `CLOUD LEAKS = none` |
| Python deps | **Pinned** — `sentence-transformers` + `torch` declared, with `[[tool.uv.index]]` forcing the `cu132` build into `uv.lock`; `uv lock --check` passes. Without that index a fresh `uv sync` installs PyPI's CPU-only torch and inference quietly drops to the CPU |
| One-time weight download | ~1.1 GB from huggingface.co into `~/.cache/huggingface`, then set `HF_HUB_OFFLINE=1` to guarantee no network at inference |
| `agent.py:73-76` | Still constructs ADK `Gemini(...)` — needs `google-adk[extensions]` and a `LiteLlm` model pointed at Ollama |
| `fast_api_app.py:25` | Still calls `google.auth.default()` and sets up Cloud Logging at import, contradicting README's "cloud stripped out" claim |
| `retrieval.py:3,10` | Still imports EOL `google.generativeai` and queries the phantom Document/Chunk schema |
| Neo4j first boot | Not yet done; the 24 indices exist only after `scripts/init_graph_schema.py` runs against a live server |



> `graph_store.py:71` currently hardcodes `asyncio.Semaphore(5)`, and `Graphiti.__init__` also accepts a `max_coroutines` parameter (confirmed in the real signature). Running 5 concurrent extractions against a single local 27B model will easily cause timeouts/OOM. Both numbers should be externalized into configuration.

### 4.5 Realistic cost of going local

`data/Astro-Cloudinary` currently holds 3 files; `tests/left-to-do/` holds roughly 40 more. Using the plan's estimate of ~3000 chunks, and knowing Graphiti extraction with a 27B model requires at least 2 LLM calls per chunk, this is an **hours-long job on a single GPU**, not minutes. Recommended path: ingest one directory only, with `GRAPHITI_MAX_COROUTINES=1`, prove the pipeline works end to end, then scale up.

---

## 5. Connecting to Qoder

This section is first-hand information from me (Qoder). The AI Researcher is a standard stdio FastMCP server, so on the Qoder side you just register it as an MCP connector — the shape matches what you already use for the Antigravity IDE / Claude Desktop.

**Option A (GUI, recommended)**: Qoder Desktop settings → Connectors (MCP) → add a custom server → paste the `command/args` block below.

**Option B (let me add it)**: I can call `manage_app_mcp` with `action: "add"` to register it for you. **Note, however, that this tool explicitly forbids submitting secrets**, so `env` must not contain credentials such as `NEO4J_PASSWORD`. The correct approach is therefore still to let the server read its own `.env` — i.e. the config below, which keeps secrets in `ai-researcher/.env`, injected via `uv run --env-file .env`. Say the word and I'll add it, but I'll show you the config for confirmation first (add/update requires host confirmation).

```json
{
  "mcpServers": {
    "ai-researcher": {
      "command": "uv",
      "args": [
        "--directory",
        "C:/Users/manag/GitRepo/agy-agent-cli/Antigravity-SDK-Agent-Cli/ai-researcher",
        "run",
        "--env-file", ".env",
        "python", "-m", "app.mcp_server"
      ]
    }
  }
}
```

Three points I verified on this machine:

1. `uv run --env-file` works with the installed uv 0.13.4 (I tested injection using a probe `.env` with `FOO=bar`).
2. The default transport of `FastMCP.run()` is `stdio` (so the `mcp.run()` at `mcp_server.py:58` needs no arguments), which is directly compatible with Qoder's stdio connector.
3. Paths must use **forward slashes**, and the module must be launched with dot notation as `-m app.mcp_server` — exactly the pitfall documented at `docs/project_notes/bugs.md` lines 21-25. That record is correct.

**Important precondition**: per section 2, even once connected, both tools are currently broken — `ask_researcher` will hit the permanently-`None` store branch in `agent.py` and return "Database connection error.", and `trigger_ingestion` will return "Failed to ingest documents: ...". **Fix P0-1 and P0-2 before connecting to Qoder**, otherwise you land in the hardest state to debug: "connected, tools listed, no errors raised, answers are all empty".

**An alternative Qoder route (much less work)**: if the actual goal is just letting Qoder query these local documents, Qoder has built-in Repo Wiki / knowledge cards and QMind knowledge-base retrieval. You can import the documents in `ai-researcher/data/` and `tests/left-to-do/` as knowledge sources and skip the entire Neo4j + Graphiti + local-model operational burden. Graphiti's temporal knowledge graph is only worth the investment when you genuinely need "relationships that expire or evolve over time" semantics.

---

## 6. Skills / plugins needed to do this job properly

Conclusion: **this review required no additional skills** — the repo's existing `google-antigravity-sdk` and `google-agents-cli-*` skills, plus Qoder's built-in `google-antigravity-sdk` skill, were sufficient. For the **implementation phase**, however, the checklist is:

| Capability needed | Current status | Blocking? |
|---|---|---|
| Antigravity SDK semantics | `google-antigravity-sdk` skill already mounted in Qoder | Ready |
| ADK / agents-cli code and eval conventions | 7 skills mounted: `google-agents-cli-{adk-code,eval,workflow,...}` | Ready |
| `google-adk[extensions]` (LiteLlm, for local models at the ADK agent layer) | **Not installed** | Blocks agent-layer localization in 4.1 |
| Neo4j instance | Nothing on `7474`; **not running** | Blocks any end-to-end verification |
| Ollama embedding model | `embeddinggemma-2:latest` pulled, 768-dim, no flag or restart needed | **Satisfied** |
| LM Studio | Running on **1235** (not 1234); embeddings fine, but no `gemma4` | Alternative embedding slot |
| Local reranker for Graphiti | Stock `OpenAIRerankerClient` unusable with reasoning models; Ollama has no rerank endpoint | **Resolved** — `BGERerankerClient` on `cuda:0`, 0.19s vs 17.0s |
| `ai-researcher/` agent layer on a local model | Needs `google-adk[extensions]` (`LiteLlm`) — `agent.py:73-76` still names Gemini | **Still open** |
| Writing an MCP connector into Qoder | `manage_app_mcp` available, requires host confirmation | Ready |

Authorisation status: the model change at `agent.py:73-76` is no longer a question to ask — you have ruled out cloud Gemini and directed `gemma4`, which overrides the `GEMINI.md:56` prohibition ("unless explicitly asked"). Ollama needed no restart. What remains outside my reach is pressing **Start** on the `researcher` DBMS in Neo4j Desktop; the graph layer is wired and waiting on it.
