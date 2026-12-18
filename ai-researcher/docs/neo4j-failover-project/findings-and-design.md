# FalkorDB ↔ Neo4j Backend & Failover — Findings & Design

> Companion to `README.md`. Research notes + design proposal.
> Branch `feat/neo4j-failover-backend-design` · 2026-12-18
> Scope: `ai-researcher` (domain-isolated knowledge-graph RAG service).

---

## 1. TL;DR

- **One in-memory driver object**, pointed at **one** physical backend, chosen at startup by `GRAPH_BACKEND`.
- FalkorDB and Neo4j are **two independent silos** — different runtimes, protocols, ports, and disk volumes. No sync, no mirror, no automatic failover.
- Neo4j is currently **empty** (4 bootstrap nodes); FalkorDB holds the corpus.
- Switching is manual: edit `.env` + restart the process.
- Re-ingesting into Neo4j re-pays full HF extraction — there is no copy tool today.

## 2. Current architecture & behavior

### 2.1 Single driver, single destination

The app holds **one** Graphiti client with **one** `driver` attribute. That object is what every ingest and every search goes through. `build_driver()` returns *either* a `FalkorDriver` *or* a `Neo4jDriver` — never both — based on a single env var read once at import.

### 2.2 Code map (exact references)

| Concern | File:Line |
|---|---|
| Backend selection (single string) | `app/graph_store.py:129` — `GRAPH_BACKEND = os.environ.get('GRAPH_BACKEND', 'falkordb')` |
| Driver factory (falkordb OR neo4j) | `app/graph_store.py:591-619` — `build_driver()` |
| Neo4j branch | `app/graph_store.py:607-616` |
| Single driver assigned | `app/graph_store.py:628` — `graph_driver, self.uri = build_driver()` |
| Store singleton | `app/graph_store.py:975-980` — `get_store()` |
| FalkorDB RDB snapshot on exit | `app/graph_store.py:175-192` — `flush_falkordb_snapshot()` (only if backend == falkordb) |
| Ingestion loop + skip-existing | `app/graph_store.py:838-962` — `store_chunks()` |
| Search (no failure guard) | `app/graph_store.py:701-707` — `search()` |
| Containers/ports/volumes | `docker-compose.yml` — falkordb default; `neo4j` under `profiles: [neo4j]` |
| Active backend | `.env` — `GRAPH_BACKEND='falkordb'`, `LOCAL_LLM_PROVIDER='hf'` |

### 2.3 Behavior when FalkorDB fails

- **Nothing auto-starts or auto-selects Neo4j.** The app keeps pointing at FalkorDB.
- **Ingestion** (`store_chunks`): each chunk's `add_episode` raises a connection error → caught per-chunk → logged as `[ERROR n] Failed chunk ...`; those chunks are silently not written; the run keeps failing against FalkorDB.
- **Query/answering** (`search()`): no guard → the connection error propagates and `ask_researcher` errors out.
- **Inventory/counts** (`get_existing_episode_names`, `count_episodes`): wrapped in `try/except` returning `set()` / `0` → you would see a misleading **0 ingested** while FalkorDB is down.
- Neo4j is defined under `profiles: [neo4j]`, so plain `docker compose up -d` does not even start it.

## 3. Measured findings (2026-12-18)

| Store | Image size | Data volume | Actual graph data |
|---|---|---|---|
| FalkorDB | 684 MB | **77.76 MB** | real corpus (RDB snapshot) |
| Neo4j | 961 MB | **542.6 MB** | **2.6 MB** — 4 nodes, 4 relationships |

Neo4j volume breakdown (from inside the container):

```text
/data/databases/neo4j     = 2.6 MB    # actual graph (4 nodes, 4 rels = empty)
/data/databases/system    = 1.3 MB    # Neo4j own system database
/data/transactions        = 515 MB    # preallocated write-ahead log
```

The transaction dir is two **preallocated 256 MB** files:

```text
neostore.transaction.db.0  = 268,435,456 bytes  (256 MB)
checkpoint.0               = 1 MB
```

**Why Neo4j looks ~7x the size of FalkorDB:** it is **preallocated WAL**, not data. Neo4j reserves a fixed 256 MB transaction log per database at startup (for both `neo4j` and `system`), so an *empty* Neo4j still reserves ~512 MB. FalkorDB persists as a single compact Redis `dump.rdb` (77.76 MB = the whole corpus, no preallocation bloat). Image size differs because Neo4j is a JVM app + full server + APOC plugin.

> NOTE: the memory of testing both DBs on the same questions was likely an earlier session. In the **current** state Neo4j has 4 nodes and no corpus — A/B testing Neo4j *today* returns nothing until it is populated.

## 4. Mental model: one object, one destination

Single driver means **one in-memory object with one destination**, not one object fanning out to two databases.

- **Meaning 1 (object):** the app holds one Graphiti client with one `driver` attribute — true, and it is what all reads/writes flow through.
- **Meaning 2 (target):** that object is concretely a `FalkorDriver` (Redis protocol, `:6379`) **or** a `Neo4jDriver` (Bolt protocol, `:7687`) — never both.

Two different runtimes (Redis-stack vs JVM), two protocols, two ports, two disk volumes. It is a *pointer to one backend*, not a *multiplexer over two*.

Analogy: one file explorer, currently pointed at C: — saving to C: does not also write to D:. One driver means exclusivity, not sharing.

Starting the Neo4j container just boots an idle server; it does not re-point the driver. Neo4j stays empty because the driver is still the `FalkorDriver` from `.env`.

## 5. Re-ingestion & migration (no copy tool today)

The only dedupe guard in `store_chunks()` is episode-name matching. On an **empty** Neo4j there are zero existing names, so nothing skips — every chunk goes through full extraction again:

```text
chunk -> HF DeepSeek Flash (LLM extraction) -> Ollama embeddinggemma-2 (embeddings) -> Neo4j write
         (billed per token)                    (local, fast/free)
```

Three practical paths:

**A) Re-ingest everything (turnkey, most expensive).**
Set `GRAPH_BACKEND='neo4j'` -> restart -> run the pipeline. Gives a fully-populated Neo4j to A/B test, but costs a full second HF pass.

**B) Re-ingest a small subset (cheap A/B test).**
Ingest one manual/domain into Neo4j, ask the same questions in both, compare. Minimal HF spend, fast.

**C) One-time data copy FalkorDB -> Neo4j (no LLM, but new code).**
Both backends store the **same Graphiti model** — `Episodic` + raw text, `Entity` with `name_embedding`, `EntityEdge` with `fact_embedding`, `Community`, plus the `MENTIONS`/`RELATES_TO` topology. So you *can* copy the already-extracted graph across **without re-running the LLM or embeddings**: read everything out of FalkorDB and write it into Neo4j via `Neo4jDriver`, then rebuild the range/fulltext indices. This is the only way to get Neo4j parity without re-paying HF.

> Note: `scripts/migrate_to_domains.py` is **FalkorDB -> FalkorDB** (uses `GRAPH.COPY`); there is no FalkorDB->Neo4j copy tool yet. Option C is an engineering task (map RedisGraph records -> Graphiti `EntityNode`/`EntityEdge`, preserve UUIDs/`group_id`/embeddings/topology, rebuild indices), not a built-in feature.

## 6. Proposed design: health-check + driver-swap + get_status

### 6.1 Goals
- Detect primary (FalkorDB) outage and **swap the driver** to Neo4j without a crash.
- **Know the difference** between fallback-active and fallback-has-no-data.
- Surface state to the user via the MCP server.

### 6.2 Backend state machine
- `PRIMARY` — FalkorDB healthy; normal operation.
- `DEGRADED` — primary down, Neo4j active **and has data**.
- `DEGRADED_NO_DATA` — primary down, Neo4j active but **empty** (answers will be wrong/empty -> must alert loudly).
- `ERROR` — both down.

Reconnect policy: periodic background retry of primary; optionally auto-promote back to `PRIMARY` on recovery (log it).

### 6.3 Sketch (Python, in GraphitiStore)
```python
# Pseudocode only - not implemented.
async def check_health(self) -> bool:
    try:
        await self.client.driver.execute_query('RETURN 1')
        return True
    except Exception:
        return False

async def ensure_backend(self):
    if await self.check_health():
        return
    # primary down -> swap to fallback (once)
    if self.backend == 'falkordb':
        self.backend = 'neo4j'
        graph_driver, self.uri = build_driver()  # builds Neo4jDriver
        self.client.driver = graph_driver
        self.mode = 'DEGRADED'
        self.has_data = await self._count_nodes() > 0
        if not self.has_data:
            self.mode = 'DEGRADED_NO_DATA'
```
(Real implementation must rebuild/reuse the embedder + reranker, and gate `setup_schema` on the new driver.)

### 6.4 get_status MCP tool
Expose a read-only tool returning structured fields:

- `active_backend`: `falkordb` or `neo4j`
- `mode`: `PRIMARY` | `DEGRADED` | `DEGRADED_NO_DATA` | `ERROR`
- `backend_health`: `ok` or `down`
- `has_data`: boolean
- `node_count`: integer
- `last_failover_at`: ISO timestamp or null
- `reason`: short string (e.g. primary connect refused)

### 6.5 Harness alert — important limitation
An MCP server can only **return data** — it cannot force a modal/pop-up in the harness. The alert box is a **harness-side** feature: the client polls `get_status` (and/or reads a `_status` field on tool responses) and renders a warning banner when `mode != PRIMARY`, especially `DEGRADED_NO_DATA`.

### 6.6 The data-silo problem (key risk)
Because the two are independent silos, auto-failing over to Neo4j gives an **empty** graph = service up, answers gone. Options:
1. **Accept degraded** with a loud `DEGRADED_NO_DATA` alert (correct but low utility).
2. **Periodic copy/sync** FalkorDB -> Neo4j (keeps fallback useful; extra code + overhead).
3. **Re-ingest subset** into Neo4j (option B above) for parity.

Cross-engine auto-failover only makes sense once one writes to both (or the fallback is populated).

## 7. Open questions for engineers
- Sync vs. silo: should the fallback actually contain data, or is `DEGRADED_NO_DATA` acceptable?
- Failback: auto-promote when primary recovers, or require manual?
- Data parity strategy: option C copy script vs. re-ingest subset vs. continuous sync?
- Where should the harness read `get_status` (poll interval, banner text, severity per mode)?
- Vector index: add Neo4j native vector index (HNSW) later, or keep Graphiti inline `vector.similarity.cosine()` brute-force?

## 8. References
- `ai-researcher/app/graph_store.py` (keys: 129, 591-619, 628, 975-980, 175-192, 838-962, 701-707)
- `ai-researcher/docker-compose.yml`, `ai-researcher/.env`
- `docs/project_notes/local_llm_and_qoder_report.md` — finding P2-14 (no CREATE VECTOR INDEX; inline cosine)
- Graphiti `0.31.2`: `driver/neo4j_driver.py:215-225` (range+fulltext only), `driver/neo4j/operations/search_ops.py:150-155` (inline cosine)
