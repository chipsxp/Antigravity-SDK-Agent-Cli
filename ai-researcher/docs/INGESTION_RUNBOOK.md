# Ingestion Runbook — How to Run Ingestion Correctly

> **Audience:** anyone (human or AI agent) starting, resuming, or debugging a long ingestion run.
> **Last verified:** 2026-12-18 (this incident).
> **Companion:** `docs/neo4j-failover-project/README.md` (backend / failover notes).

## TL;DR — the one rule

Run ingestion with the **`ai-researcher/.venv` interpreter** (Python 3.12, `graphiti-core 0.31.2`).
Do **NOT** run it with the repo-root `.venv` (Python 3.14 — it has no `graphiti_core`).

Correct (either works, both use ai-researcher/.venv):
```powershell
# A) explicit venv python — most deterministic, no uv involved
cd ai-researcher
.\.venv\Scripts\python.exe reingest_run.py strapi sanity astro-cloudinary

# B) uv from inside ai-researcher — uv resolves the project .venv and ignores a mismatched active VIRTUAL_ENV
cd ai-researcher
uv run python reingest_run.py strapi sanity astro-cloudinary
```

Wrong (this is the trap):
```powershell
# If the repo-root .venv (Python 3.14) is active, bare `python` FAILS:
cd ai-researcher
python reingest_run.py strapi    # -> ModuleNotFoundError: No module named 'graphiti_core'
```

## Why it matters (measured 2026-12-18)

| Interpreter | Python | graphiti-core | Works? |
|---|---|---|---|
| `ai-researcher/.venv/Scripts/python.exe` | 3.12 | 0.31.2 | YES |
| repo-root `.venv/Scripts/python.exe` | 3.14 | (absent) | NO — import fails |
| `uv run python` from `ai-researcher/` | 3.12 (project venv) | 0.31.2 | YES |

- The repo-root `.venv` is a Python 3.14 env that does NOT contain `graphiti-core`. If it is the active `VIRTUAL_ENV`, a bare `python` resolves to it and ingestion crashes on import.
- `uv run` from `ai-researcher/` targets `ai-researcher/.venv` (per `uv.lock`, graphiti-core 0.31.2). Its warning `VIRTUAL_ENV ... does not match the project environment path .venv and will be ignored` is GOOD — it is refusing the wrong root venv and using the right one.
- Data consistency: both correct methods use graphiti 0.31.2, so the graph is written with a consistent schema/version either way.

## Verify which interpreter a running job uses

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'reingest_run' } |
  Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | Format-List
```
You should see `ai-researcher\.venv\Scripts\python.exe` (or its uv-managed base) — NOT the repo-root `.venv`.

## Resuming / stopping safely

`reingest_run.py` is a resumable sequential re-ingester. Every domain uses the append-only pipeline with `skip_existing=True`, so:
- Re-running **continues where it stopped** (already-ingested chunks are skipped by episode name).
- Stopping mid-run (Ctrl+C / kill) is **safe**; completed chunks are persisted (FalkorDB gets a BGSAVE on clean exit).

Usage:
```powershell
uv run python reingest_run.py <domain> [<domain> ...]
# e.g.
uv run python reingest_run.py strapi sanity astro-cloudinary
```

Log convention (as used for the overnight runs):
```powershell
uv run python reingest_run.py strapi sanity astro-cloudinary > reingest.log 2> reingest.err
```
- `reingest.log` = per-domain `INGEST START / DONE / FAILED` markers.
- `reingest.err` = chunk-level progress, `[Usage]` cost lines, and `[ERROR n] Failed chunk ...` failures.

## Large-graph tuning (FalkorDB) — REQUIRED at scale

Graphiti does **no vector index** (see `neo4j-failover-project/findings-and-design.md`, finding P2-14); semantic dedup uses inline `vector.similarity.cosine()` over the whole group. Past a few thousand nodes that brute-force scan exceeds FalkorDB defaults and ingestion logs `Query timed out` / `Max pending queries exceeded`.

Defaults that bit us: `TIMEOUT=1000` ms, `MAX_QUEUED_QUERIES=25`. Raise them live (persist only for the running server; re-apply after a FalkorDB restart):
```powershell
docker exec ai-researcher-falkordb redis-cli GRAPH.CONFIG SET TIMEOUT 60000
docker exec ai-researcher-falkordb redis-cli GRAPH.CONFIG SET MAX_QUEUED_QUERIES 200
# verify
docker exec ai-researcher-falkordb redis-cli GRAPH.CONFIG GET TIMEOUT
docker exec ai-researcher-falkordb redis-cli GRAPH.CONFIG GET MAX_QUEUED_QUERIES
```
Failed chunks are NOT persisted -> they are retried automatically on the next run. A final mop-up pass (`reingest_run.py strapi sanity astro-cloudinary`) cleans up any stragglers.

> Longer-term fix: add a real vector index (FalkorDB vector index, or migrate to Neo4j native HNSW) so dedup stops being O(N) per chunk — tracked in `docs/neo4j-failover-project/`.

## Do NOT

- Do **not** run `python reingest_run.py` while the repo-root `.venv` (Python 3.14) is active.
- Do **not** delete or recreate `ai-researcher/.venv` mid-project (it holds graphiti 0.31.2 matching the data schema).
- Do **not** assume the two backends share data — FalkorDB is the live store; Neo4j is a separate, empty silo (see failover notes).
