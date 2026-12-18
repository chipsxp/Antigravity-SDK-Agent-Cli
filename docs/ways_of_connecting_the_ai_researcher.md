# Ways of Connecting the AI-Researcher

How clients reach the `ai-researcher` agent, and how to pick the transport.

## One agent, three surfaces
| Surface | Entrypoint | Speaks | Who uses it |
|---|---|---|---|
| Terminal CLI | `scripts/ask.py` (`InMemoryRunner`) | Python | you, scripts, tests |
| MCP server | `app/mcp_server.py` (6 tools) | MCP (JSON-RPC) | Cline, Antigravity, coding harnesses |
| ADK Web / FastAPI | `app/fast_api_app.py` (`uvicorn ... :8080` / `adk web`) | HTTP REST + browser | humans, web apps |

The same agent answers identically on all three (the repo's E2E "Gate 3" checks parity).

## MCP transports (for the `app.mcp_server` surface)
MCP is transport-agnostic; the same server code is exposed over:

### 1. stdio (local child process)
- Client **spawns** the server and talks JSON-RPC over stdin/stdout.
- Local, 1 client per process, no ports/auth; lifecycle tied to the client.
- **Gotcha:** stdout is the protocol channel, so any stray `print()` corrupts it (why this repo sends logs to **stderr**).
- Best for a single local harness on one desktop.

### 2. stdio-through-docker
- Same stdio, but `command = docker run -i --rm <image> python -m app.mcp_server` so the container becomes the child process.
- Purpose: container isolation/reproducibility **without** giving up the simple local lifecycle.
- Needs to reach FalkorDB (:6379) / Ollama (:11434) via a shared Docker network or `host.docker.internal`; GPU (`--gpus all`) for the CUDA reranker (or CPU fallback).
- Still 1:1 and pays cold start per launch.

### 3. HTTP/SSE (Streamable HTTP) - the shared-service option
- Server runs as a long-lived HTTP endpoint, e.g. `http://host:8080/mcp`; clients connect by URL.
- **One process, many clients**, remote-capable, warm (no per-launch cold start), supports auth + streaming (SSE inside Streamable HTTP).
- Needs a small code change: `mcp.run(transport="streamable-http", host="0.0.0.0", port=8080)`.
- Writes reach all clients, so bind `127.0.0.1` (same machine) or `0.0.0.0` + TLS/auth (LAN).

## Decision guide
| Need | Use |
|---|---|
| One local harness (Cline), simplest | stdio (venv python + PYTHONPATH) |
| One harness, isolated deps | stdio-through-docker |
| **One server to many harnesses / remote** | **HTTP/SSE in a container exposing a URL** |

## Image vs container, and "after development"
- **Image** = frozen snapshot (code + deps) built from the Dockerfile at a point in time; it does **not** track edits.
- **Container** = a running instance.
- Dev: rebuild, or bind-mount code (`-v .:/code`) for live edits.
- Done: `uv lock` then `docker build -t ai-researcher-mcp:1.0 .` then `docker run -d -p 127.0.0.1:8080:8080 --add-host=host.docker.internal:host-gateway --env-file .env -v ./data:/code/data ai-researcher-mcp:1.0`.
- Rebuild only when shipping a new version.

## Container image requirements (HTTP MCP)
- CMD runs the **MCP server** with streamable-http (not `fast_api_app`).
- Keep **secrets out** of the image (`HF_HUB_API_TOKEN` etc. via `--env-file`).
- Reach FalkorDB + Ollama (shared Docker network / `host.docker.internal`).
- torch/GPU: pyproject forces CUDA torch, so either `--gpus all` or use CPU-only torch / optional reranker.
- The **graph lives in FalkorDB's volume**, so rebuilding the MCP image does not lose ingested data; bind-mount `data/` for manuals.

## Current setup on this machine
- Cline MCP entry (`~/.cline/data/settings/cline_mcp_settings.json`): **stdio**, venv python + `PYTHONPATH` + `timeout: 90` (startup ~16s exceeds Cline's 10s default).
- Exposes: `list_domains`, `list_ingested_manuals`, `list_domain_memories`, `record_engineering_experience`, `trigger_ingestion`, `ask_researcher`.
