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
