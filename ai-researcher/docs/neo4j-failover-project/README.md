# Neo4j ↔ FalkorDB Backend & Failover Project

> **Status:** RESEARCH + DESIGN ONLY — nothing implemented yet
> **Branch:** `feat/neo4j-failover-backend-design`
> **Last updated:** 2026-12-18
> **Scope:** `ai-researcher` — the domain-isolated knowledge-graph RAG service

---

## 🚨 READ THIS FIRST — current state (don't assume sync)

These are the facts that will bite anyone (including the author) who touches this next:

- **Active backend = FalkorDB.** `GRAPH_BACKEND="falkordb"` in `ai-researcher/.env`.
- **Neo4j graph is EMPTY** (4 bootstrap nodes). It has never received FalkorDB's data.
- **No automatic failover, no mirror, no sync, no "backup."** The two are fully independent silos.
- Starting the Neo4j container (`docker compose --profile neo4j up -d neo4j`) does **NOT** redirect the app.
- Only editing `GRAPH_BACKEND` **and restarting the process** changes which DB is used.
- Therefore, answering questions "against Neo4j" today returns **nothing** until data is ingested/migrated into it.

## What this project is

Two interchangeable graph backends behind Graphiti:

| | FalkorDB (primary) | Neo4j Community (fallback) |
|---|---|---|
| Protocol | Redis `:6379` (+ UI `:3000`) | Bolt `:7687` (+ HTTP `:7474`) |
| Runtime | Redis stack (memory-first graph) | JVM / Java |
| Docker volume | `ai-researcher_falkordb-data` | `ai-researcher_neo4j-data` |
| Role today | active (holds the corpus) | idle fallback (empty) |

**Problem to solve:** today the switch is manual-only (`GRAPH_BACKEND` + restart), with no health awareness and no user notification. We want:

1. A **health-check + automatic driver-swap** fallback (FalkorDB down → Neo4j takes over, and back).
2. A **`get_status` MCP tool** so the agent/harness can surface backend state and warn the user.

## Design premise (important)

We are **not** trying to make FalkorDB and Neo4j hold identical data ("same database"). We accept **two silos**; the fallback is a **switch** between them. That has a real cost — see `findings-and-design.md` § Data-silo problem.

## Where the details live

- **Research + measured findings + full design writeup:** [`findings-and-design.md`](findings-and-design.md)

## Next steps / how to continue

- [ ] Agree on sync-vs-silo semantics (see `findings-and-design.md` § Data-silo problem).
- [ ] Prototype health-check + driver-swap in `app/graph_store.py`.
- [ ] Add `get_status` tool to the MCP server + define the harness-side alert.
- [ ] Decide FalkorDB→Neo4j data strategy (re-ingest subset vs. copy script).

## Reminder to future-me

This is a long-running project. When you come back: **read the "READ THIS FIRST" section above before running anything.** The backend is switched by `GRAPH_BACKEND` alone — never assume both stores are populated.
