# Architectural Decision Records

### ADR-001: Use Graphiti-Core for Neo4j Integration (2026-06-25)

**Context:**
- Need a robust temporal knowledge graph and memory layer backed by Neo4j.
- Initially planned to use `zep-python` and mock graph stores.

**Decision:**
- Use the official `graphiti-core` Python SDK.

**Alternatives Considered:**
- Manual Neo4j node/edge tracking → Rejected: too complex to maintain bi-temporal schemas manually.
- Standard Zep vector store → Rejected: doesn't leverage the full temporal capabilities of Graphiti.

**Consequences:**
- ✅ Automatic extraction of nodes and edges.
- ✅ Handles temporal context (valid_at, invalid_at).
- ❌ Requires ensuring the environment matches the Graphiti dependencies exactly.

### ADR-002: Use Bright Data MCP for Web Scraping (2026-06-25)

**Context:**
- Need to ingest live SDK documentation and frameworks into the agent's knowledge base.

**Decision:**
- Integrate the Bright Data MCP server for scraping URLs into LLM-optimized Markdown.

**Alternatives Considered:**
- Custom Python scraping with BeautifulSoup → Rejected: prone to bot-blocking and formatting issues.
- Third-party APIs like Jina Reader → Rejected: Bright Data MCP provides deep integration with our existing agent harness tools.

**Consequences:**
- ✅ Direct Markdown output ready for chunking and ingestion.
- ❌ Requires `PRO_MODE=true` and an API token.

### ADR-003: Expose ADK Agent via MCP using InMemoryRunner.run_debug (2026-06-27)

**Context:**
- We need to expose the AI Researcher agent to external clients (like Claude Desktop or the IDE harness) via the Model Context Protocol (MCP).
- ADK Agents do not have a generic `.run()` method; they require a Session and an Event Runner to stream results asynchronously, which adds heavy boilerplate to synchronous server tools.

**Decision:**
- Wrap the ADK Agent inside an MCP Server (`FastMCP`), utilizing `InMemoryRunner.run_debug(query)` as the execution bridge.
- Strictly redirect all diagnostic output (e.g. `print`) to `sys.stderr` to prevent JSON-RPC protocol corruption over standard I/O.

**Alternatives Considered:**
- Deploy via Google Cloud Run with A2A (Agent-to-Agent) endpoints → Rejected: Too heavy for local iteration and testing.
- Manual `InMemoryRunner.run_async` streaming → Rejected: Requires manually composing `types.Content` objects and managing session IDs boilerplate just for a simple synchronous tool bridge.

**Consequences:**
- ✅ Exposes the full agent reasoning loop via standard MCP protocol.
- ✅ `run_debug` abstracts all session management, making the MCP tool code extremely concise.
- ❌ Raw text extraction is required (`event.content.parts[0].text`) to strip binary thought signatures from the Gemini API before returning to the MCP client.

### ADR-004: Replace Neo4j Desktop with FalkorDB and Graphiti Driver (2026-10-27)

**Context:**
- Neo4j Desktop creates local databases governed by Neo4j's proprietary Enterprise "for Developers" evaluation terms, prohibiting production use and complicating public distribution through GitHub.
- We need a 100% locally runnable, open/shareable temporal knowledge graph backend integrated with Graphiti and local LLMs (Ollama / LM Studio).

**Decision:**
- Adopt FalkorDB via Docker (`falkordb/falkordb`) as the primary graph backend for `ai-researcher` using Graphiti's official `FalkorDriver`.
- Provide an environment-variable toggle (`GRAPH_BACKEND=neo4j`) allowing users to optionally target Neo4j Community Edition (GPLv3) via Docker.
- Eliminate raw Cypher and `google-generativeai` direct bindings from `RetrievalEngine` in favor of backend-agnostic Graphiti search.
- License the project repository under the **MIT License** for public distribution to all users.

**Alternatives Considered:**
- Kuzu / LadybugDB → Rejected: Upstream Kuzu is archived/deprecated in Graphiti-core.
- Amazon Neptune → Rejected: Cloud-managed only, not locally runnable.
- Pure Neo4j Community → Preserved as optional profile, but FalkorDB selected as default due to low latency, GraphBLAS representation, and native Graphiti support.

**Consequences:**
- ✅ Full public GitHub distribution compliance under the repository's **MIT License** without bundling proprietary enterprise database binaries.
- ✅ Verified FalkorDB SSPLv1 (Version 1, Oct 16, 2018) terms: Section 13 applies only to offering FalkorDB as a managed/hosted service to third parties; free public code distribution on GitHub with local Docker execution is completely compliant.
- ✅ Native Docker Compose deployment with ports bound to `127.0.0.1`.
- ✅ Backend-agnostic search and memory using local Ollama models (`gemma4:12b` and `embeddinggemma-2:latest`) and BGE reranker.

### ADR-005: Domain-Isolated Manual Graphs, Per-Field Engineering Memory & Read-Only E2E Project Awareness (2026-12-05)

**Context:**
- Expanding `ai-researcher` across unrelated technical fields (`web-cms`, `adk-cli`, `3d-modeling`, and future domains like `pi-langchain`) causes vector cosine and BM25 similarity collisions on shared vocabulary (`Node`, `Scene`, `Plugin`, `Component`, `Agent`, `Session`) if manuals or experiences share a single flat graph.
- Duplicating the entire `ai-researcher` server and GPU reranker per project/field wastes VRAM and forces re-ingesting manuals across projects, while ingesting raw project codebases or E2E logs bloats the graph database.
- Debugging workflows also need structured memory of E2E bugs detected, root-cause theories, code edits applied, and explicit `fixed` (`yes`/`no`/`pending`) outcomes, plus sub-second metadata listing and warm model retention (`OLLAMA_KEEP_ALIVE="1h"`, `HF_HUB_OFFLINE="1"`).

**Decision:**
- Organize manuals under `ai-researcher/data/<domain>/<manual>/` with dynamic domain folder discovery (`app/domains.py`).
- Leverage Graphiti's `group_id` multi-graph routing (`FalkorDriver.clone(database=group_id)` on FalkorDB; `WHERE n.group_id = $group_id` on Neo4j Community fallback) to provision **two physically isolated graphs per domain** inside the single FalkorDB container:
  1. `<domain_slug>` (e.g., `web_cms`, `adk_cli`, `3d_modeling`) strictly for framework manual chunks and entities.
  2. `<domain_slug>__memory` strictly for structured engineering/E2E experiences (`e2e_bug`, `root_cause_theory`, `code_edits_or_solution`, `fixed: yes|no|pending`), with deterministic non-blocking background persistence (`asyncio.create_task`) in `mcp_server.py`.
- Keep external ongoing project awareness (`project_path`) strictly **zero-ingestion**: inspect E2E harness logs read-only (`app/project_context.py`) and write Markdown reports directly to `<project_path>/docs/research_reports/`.

**Alternatives Considered:**
- Separate Docker containers and `ai-researcher` copies per project/domain → Rejected: multiplies 1.1 GB GPU reranker VRAM usage and forces redundant manual ingestion.
- Single shared graph with prompt-level domain filtering → Rejected: vector HNSW and BM25 candidates still collide across fields before LLM synthesis.

**Consequences:**
- ✅ 100% physical vector, BM25, entity, and memory isolation between fields (`web_cms`, `adk_cli`, `3d_modeling`, ...) inside one FalkorDB container and one GPU reranker singleton.
- ✅ Both proven fixes (`fixed="yes"`) and disproven root-cause theories (`fixed="no"`) are preserved per field without polluting manual chunks or unrelated domains.
- ✅ Sub-second `list_domains`, `list_ingested_manuals`, and `list_domain_memories` MCP tools plus warm 1-hour Ollama model retention.

### ADR-006: Two-Layer 100% Local Google ADK Evaluation & System E2E Harness (2026-12-27)

**Context:**
- Initial E2E scripts (`scripts/e2e_verify_all_domains.py`) only verified connectivity, `>=80`-char output length, and a single broad keyword—leaving semantic correctness, RAG grounding faithfulness, unanswerable abstention, turn latency SLAs, tool trajectory hygiene, `>128`-token stack-trace BM25 resilience, BGE cross-encoder vs. RRF reranking, and cross-session memory learning unmeasured.
- Google ADK's built-in `response_evaluation_score` and `hallucinations_v1` evaluators default to cloud Vertex AI / Gemini judge models, which conflicts with our 100% local, zero-cloud-key architecture (`ADR-004`).

**Decision:**
- Adopt a **Two-Layer Local Evaluation Architecture** built natively on `google.adk.evaluation`:
  1. **Layer 1 — Native ADK `.evalset.json` + `EvalConfig` (`tests/eval/`, `app/eval/custom_metrics.py`, `scripts/run_adk_eval.py`):** Combines ADK's offline `tool_trajectory_avg_score` (`ANY_ORDER`, `ignore_args=True`), `response_match_score` (ROUGE-1), and automatic efficiency metrics (`invocation_duration_v1`, `tool_call_count_v1`, `inference_call_count_v1`, `token_usage_v1`) with 4 custom in-process evaluators (`local_answer_correctness`, `local_grounding_faithfulness` backed by local Ollama `qwen3:8b-16k`, `latency_sla_score` enforcing `<=30.0s` / `20.0s` warning with `parallelism=1`, and `tool_hygiene_score`), synced to `app/` for visual inspection in `adk web`'s Eval tab and diffable via `--compare`.
  2. **Layer 2 — Multi-Session & Concurrency Pytest Suite (`tests/test_e2e_system_conditions.py`):** Exercises cross-session agent memory recall (`fixed="yes"` adopted vs. `fixed="no"` warned against), concurrent `asyncio.gather` multi-domain isolation via ADK `ToolContext.state["active_domain"]`, `>56`-term FalkorDB BM25 stack-trace compaction, and `rrf` vs. GPU `BAAI/bge-reranker-v2-m3` `cross_encoder` telemetry.

**Alternatives Considered:**
- Vertex AI Evaluation Service (`agents-cli eval grade` cloud metrics) → Rejected: requires GCP project/region credentials and violates 100% local offline execution.
- Custom standalone Python grading script bypassing `google.adk.evaluation` → Rejected: loses `adk web` Eval tab compatibility, ADK `DurationDetails`/`TokenUsageDetails` telemetry, and standard `.evalset.json` trajectory tooling.

**Consequences:**
- ✅ 100% local, zero-cloud-key rubric and faithfulness grading (`12/12 PASSED` in both `rrf` and `cross_encoder` modes) compatible with `adk web` and JSON `--compare` regression diffs.
- ✅ Directly uncovered and fixed 4 real agent/retrieval defects (`RuntimeError: Event loop is closed` across sequential loops, Ollama ignoring `"tool_choice": "required"`, `top_k=5` single-edge starvation, and noise-token hallucination).

### ADR-007: Automatic Domain-Size Hybrid Reranker Routing (`SEARCH_RERANKER_MODE=auto`) (2026-12-28)

**Context:**
- Head-to-head 12-case ADK A/B evaluation (`docs/research_reports/adk_eval_rrf_vs_cross_encoder_comparison.md`) showed both Reciprocal Rank Fusion (`rrf`) and the neural GPU cross-encoder (`BAAI/bge-reranker-v2-m3`) passed `12/12` cases (`0.9833` correctness), while `cross_encoder` added `~749 ms/search` (`+0.63s` mean turn time) and `~1.2 GB` GPU VRAM once loaded.
- Small and medium domains (`paypal-sdk` [7], `imagekit` [20], `turso` [252], `strapi` [1,626]) gain negligible ranking uplift from neural cross-encoding, whereas large dense graphs (`astro-cloudinary` [2,888], `sanity` [4,991], and upcoming `3d-modeling` / `adk-cli` expansions) have higher lexical/vector candidate collision risk.

**Decision:**
- Default `SEARCH_RERANKER_MODE="auto"` with threshold `SEARCH_RERANKER_AUTO_MIN_CHUNKS="2000"` in `GraphitiStore._resolve_reranker_mode()`.
- Cache each domain graph's `Episodic` chunk count in memory (`<2ms` one-time Cypher count, invalidated on `flush_falkordb_snapshot()` / `store_chunks()`), routing domains `< 2,000` chunks to `rrf` (`0 ms` overhead) and domains `>= 2,000` chunks to `cross_encoder`, while preserving explicit `rrf` and `cross_encoder` overrides.

**Consequences:**
- ✅ Zero reranker latency or VRAM cost when working purely in smaller domains, while large `>=2,000`-chunk libraries automatically get neural BGE cross-encoder precision without manual `.env` toggling.
