# Bug Log

### 2026-06-25 - Context7 Library Identification (Graphiti)
- **Issue**: Attempting to resolve `zep-python` library ID in Context7 returned missing/invalid.
- **Root Cause**: The official library for Zep Graphiti is actually `graphiti-core`, not `zep-python`, which was determined by searching for "Graphiti" instead of the company name.
- **Solution**: Use `graphiti-core` SDK directly for all interactions.
- **Prevention**: Always resolve exact project names rather than broad company/vendor names when querying Context7.

### 2026-06-27 - ADK Agent Synchronous Execution (`App object has no attribute run`)
- **Issue**: Calling `.run()` on the `App` object directly causes an error since `App` does not implement standard synchronous execution. Subsequent attempts to use `InMemoryRunner.run_async()` threw `unexpected keyword argument 'prompt'` or `Session not found`.
- **Root Cause**: ADK Agents must be executed inside a `Runner` context. `run_async` requires a formal `Session` initialization and a fully constructed `types.Content` object for the `new_message` argument. 
- **Solution**: Use `InMemoryRunner(app=...).run_debug(query)` which automatically handles session creation and content wrapping under the hood.
- **Prevention**: Never assume standard LangChain `.run()` patterns for Google ADK. Always reference the runner API.

### 2026-06-27 - MCP stdio Stream Corruption
- **Issue**: MCP client hanging or failing to parse responses from the AI Researcher server.
- **Root Cause**: Interactive Python functions like `input()` and standard `print()` statements output directly to `sys.stdout`. Since the MCP protocol uses standard I/O to communicate JSON-RPC, these statements corrupt the stream.
- **Solution**: Replaced `input()` with environment variable fallbacks (`os.environ.get`) and redirected all prints to `sys.stderr` (`print(..., file=sys.stderr)`).
- **Prevention**: When building MCP servers, standard output is strictly reserved for JSON-RPC messages. Do not use interactive console blocking tools.

### 2026-06-27 - MCP Server JSON Config & Python Module Execution
- **Issue**: Attempting to run the MCP server via `uv` in `mcp.json` produced three sequential errors: `No environment file found at C:UsersGrah...` (stripped slashes), `ModuleNotFoundError: No module named 'mcp'`, and `ImportError: attempted relative import with no known parent package`.
- **Root Cause**: (1) Single backslashes in JSON were stripped as invalid escape characters. (2) `uv` was executed outside the project directory so it couldn't find the `.venv`. (3) `mcp_server.py` was executed as a file path instead of a module, breaking relative imports like `from .agent import app`.
- **Solution**: Reconfigured the MCP JSON block to use `--directory` with forward slashes (e.g., `C:/absolute/path/to/ai-researcher`), rely on the relative `.env`, and execute the server using `python -m app.mcp_server`.
- **Prevention**: Always use forward slashes for paths in JSON configs. When launching Python modules with relative imports via `uv`, always use `--directory` to set context and `-m` with dot-notation to maintain package hierarchy.

### 2026-10-29 - Graphiti `OpenAIClient` & Local Ollama Thinking Loops (`ExtractedEdges` / `EmptyResponseError`)
- **Issue**: During Graphiti episode ingestion with local Ollama `gemma4:12b`, chunks either failed with `1 validation error for ExtractedEdges: Invalid JSON: EOF while parsing a value at line 1 column 0 [type=json_invalid, input_value='']` or stalled for 20+ minutes on Markdown tables/bullet lists with `LLM returned an empty response`.
- **Root Cause**: (1) `graphiti_core.llm_client.openai_client.OpenAIClient` calls OpenAI's `/v1/responses` (`responses.parse`) endpoint and `BaseOpenAIClient.__init__` overwrites `config.max_tokens` with `DEFAULT_MAX_TOKENS = 4096`. (2) Even with `OpenAIGenericClient(max_tokens=16384)`, `gemma4:12b` has thinking mode (`<thought>`) enabled by default in Ollama and loops on dense tables/lists until hitting `max_tokens` with empty `content`. (3) Default `SEMAPHORE_LIMIT = 10` flooded a single local GPU.
- **Solution**: Subclassed `OpenAIGenericClient` as `LocalOllamaClient` in `app/graph_store.py` passing `reasoning_effort='none'` and `max_tokens=16384` to `/v1/chat/completions`, and tuned `SEMAPHORE_LIMIT=2` and `INGEST_CONCURRENCY=1`. Per-chunk ingestion on table/prose chunks dropped from 23+ minutes to 5–45 seconds with 0 errors.
- **Prevention**: Always use `OpenAIGenericClient` with `reasoning_effort='none'` (and `SEMAPHORE_LIMIT=2`, `INGEST_CONCURRENCY=1`) when running Graphiti against local single-GPU Ollama thinking models.

### 2026-11-05 - MCP Python SDK 2.x Breaking Import (`FastMCP` Renamed to `MCPServer`)
- **Issue**: After upgrading `mcp` to `2.3.0`, launching `python -m app.mcp_server` failed with `ModuleNotFoundError: No module named 'mcp.server.fastmcp'. This is mcp 2.x, where FastMCP was renamed to MCPServer (from mcp.server.mcpserver import MCPServer)`.
- **Root Cause**: In `mcp >= 2.0`, `mcp.server.fastmcp.FastMCP` was replaced by `mcp.server.mcpserver.MCPServer` and `mcp.server.fastmcp` raises a stub `ModuleNotFoundError`.
- **Solution**: Updated `app/mcp_server.py` to import `from mcp.server.mcpserver import MCPServer as FastMCP` with a fallback to `from mcp.server.fastmcp import FastMCP` for `mcp 1.x` compatibility.
- **Prevention**: Always test `--mode mcp` via `scripts/ingest_and_ask.py` after upgrading `mcp` dependencies.

### 2026-12-05 - FalkorDB `Max pending queries exceeded` & Relationship Index Drop Syntax
- **Issue**: Calling `FalkorDriver.build_indices_and_constraints(delete_existing=True)` or repeatedly calling uncached `driver.clone(database=group_id)` raised `redis.exceptions.ResponseError: Max pending queries exceeded`, and `DROP INDEX ON :HAS_EPISODE(uuid)` failed on relationship range indices.
- **Root Cause**: (1) `FalkorDriver.delete_all_indexes()` executes `asyncio.gather(*drop_tasks)` across 24 index drop queries simultaneously, overflowing FalkorDB's pending write queue, and uses legacy node-only `DROP INDEX ON :Label(prop)` syntax on relationship indices. (2) Every `FalkorDriver(...)` construction inside a running event loop schedules a background `_init_task` running `build_indices_and_constraints()`.
- **Solution**: Cached cloned drivers per `group_id` in `GraphitiStore._group_drivers`, awaited existing `driver._init_task` inside `setup_schema()`, and rebuilt indices sequentially using `DROP INDEX FOR (n:Label) ON (n.prop)` / `DROP INDEX FOR ()-[e:REL]-() ON (e.prop)`.
- **Prevention**: Always cache `FalkorDriver.clone()` instances per `group_id` and execute schema DDL queries sequentially against FalkorDB.

### 2026-12-07 - `qwen3.5:4b` `json_schema` GBNF Greedy Repetition Loop (`Unterminated string ... char 59736`)
- **Issue**: During `turso-database` ingestion with `LOCAL_INGESTION_MODEL="qwen3.5:4b"`, `doc_turso-database/agent-guides/async-io-model.md_1` (nested Rust `match &mut self.state` code block) stalled for ~23 minutes across retries and failed with `Unterminated string starting at: line 1 column 59737 (char 59736)`.
- **Root Cause**: Under `llama.cpp` `json_schema` GBNF constrained decoding with `temperature=0` and no `repeat_penalty`, 4B models can enter a greedy token-repetition loop on brace-heavy Rust/SQL chunks until hitting `max_tokens=16384` (~59.7K chars), and Graphiti's base `@retry` deterministically re-ran the identical `temperature=0` call 4 times.
- **Solution**: Updated `LocalOllamaClient` in `app/graph_store.py` with `LOCAL_INGESTION_MAX_TOKENS=3072`, `LOCAL_INGESTION_REPEAT_PENALTY=1.15`, an immediate Stage 2 retry using `response_format={"type": "json_object"}` + schema prompt at `temperature=0.25` (`repeat_penalty=1.20`), and a Stage 3 single-prompt fallback to `gemma4:12b`. Re-tested `async-io-model.md_1`: succeeded in **26.5 seconds** (down from 23m failure).
- **Prevention**: Always set `repeat_penalty >= 1.15`, bounded `max_tokens` (`3072`), and non-greedy fallback retries when running small 4B models under `json_schema` GBNF decoding on code documentation.

### 2026-12-08 - 16 GB GPU VRAM Thrashing (`CONTEXT: 131072` on `/v1/chat/completions`, Duplicate Rerankers & `$defs` Schema Echo)
- **Issue**: On a 16 GB Quadro RTX 5000 Max-Q, multi-model escalation (`qwen3.5:4b` ↔ `gemma4:12b`) and Pydantic `model_json_schema()` `$defs` echoing in `json_object` mode caused `848s` (`14.1m`) per-chunk stalls; even after pinning `gemma4:12b`, Ollama's `/v1/chat/completions` endpoint ignored `options.num_ctx=16384`, allocating a `131,072`-token KV cache (`13.5 GB` VRAM) alongside duplicate `1.2 GB` `BGERerankerClient` instances and forcing `gemma4:12b` ↔ `embeddinggemma-2:latest` disk swaps 4–6 times per chunk.
- **Root Cause**: (1) Ollama `/v1/chat/completions` ignores `extra_body.options.num_ctx` unless defined in a `Modelfile`. (2) Eager `BGERerankerClient()` loaded `1.2 GB` onto CUDA in every CLI script even when unused during ingestion. (3) Small 4B models echo `{"$defs": ...}` when shown raw Pydantic JSON Schema under `json_object` mode.
- **Solution**: Created zero-copy `Modelfile.gemma4-16k` (`ollama create gemma4:12b-16k -f Modelfile.gemma4-16k`, `PARAMETER num_ctx 16384`), pinned `gemma4:12b-16k` for both ingestion and Q&A (`repeat_penalty=1.05`, `json_schema` Stage 2 retry at `temperature=0.20`), introduced `LazyBGERerankerClient`, and added Redis `BGSAVE` on ingestion exit. VRAM usage dropped to `11,174 MiB / 16,384 MiB` (`4,974 MiB` free) with `gemma4:12b-16k` and `embeddinggemma-2:latest` co-resident simultaneously (`100% GPU`).
- **Prevention**: Always enforce `num_ctx` via an Ollama `Modelfile` alias when calling `/v1/chat/completions` on 16 GB GPUs, lazy-load PyTorch auxiliary models, and never inject raw `$defs` JSON Schemas into small-model prompts.

### 2026-12-27 - Closed Event Loop Pool Errors, Ollama Silent `tool_choice='required'` Ignore & FalkorDB 64-Word BM25 Drop
- **Issue**: Building the two-layer ADK evaluation harness exposed three subtle runtime bugs: (1) sequential `pytest-asyncio` tests / multi-`asyncio.run()` scripts raised `RuntimeError: Event loop is closed` inside `FalkorDriver` (`redis.asyncio`) and `AsyncOpenAI`; (2) `qwen3:8b-16k` occasionally answered general CS terms (`MVCC`) from parametric memory even with `"tool_choice": "required"` set; and (3) pasting verbose stack traces (`>=64` non-stopword tokens) caused Graphiti's `build_falkor_fulltext_query` (`len(' | '.join(words).split(' ')) + 1 >= 128`) to silently return `''` (zero BM25 lexical results).
- **Root Cause**: (1) Module-level `GraphitiStore` and `LocalOpenAILlm` cached async socket pools bound to the first event loop. (2) Ollama's `/v1/chat/completions` endpoint accepts `"tool_choice": "required"` without HTTP 400 yet treats it as `"auto"`. (3) RediSearch pipe separators (`|`) count as tokens in `graphiti_core`'s `MAX_QUERY_LENGTH = 128` check, halving the effective word limit to ~63 terms.
- **Solution**: Added `_ensure_active_loop()` pool rebinding in `GraphitiStore` (preserving `LazyBGERerankerClient` on GPU) and loop-keyed `AsyncOpenAI` caches in `LocalOpenAILlm` / `custom_metrics.py`; added a one-shot tool-first system directive in `_OllamaCompletionsProxy` whenever Step 1 returns ungrounded prose without `tool_calls`, plus `before_agent_callback` `{active_domain}` state initialization and `top_k=12` retrieval; and added `compact_query_for_falkor_bm25()` (`<=56` deduplicated BM25 terms paired with full-text semantic `query_vector`).
- **Prevention**: Bind long-lived async DB/HTTP clients per active event loop ID, verify `message.tool_calls` directly rather than trusting `tool_choice="required"` on local OpenAI-compatible servers, and compact BM25 queries below 56 terms for FalkorDB fulltext search.
