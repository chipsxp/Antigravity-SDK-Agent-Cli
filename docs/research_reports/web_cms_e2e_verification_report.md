# `web-cms` End-to-End Ingestion Verification Report
- **Timestamp:** `2026-12-17T12:17:27`
- **Primary Research Model:** `deepseek-ai/DeepSeek-V4.1-Flash-1214:cheapest`
- **Ingestion-Only Extraction Model:** `deepseek-ai/DeepSeek-V4.1-Flash-1214:cheapest` (auto-unloaded post-ingest)

## Gate 1: Graph Integrity & Model Lifecycle
- **VRAM Lifecycle (`deepseek-ai/DeepSeek-V4.1-Flash-1214:cheapest` unloaded):** `PASS`
- **`web_cms` Extracted Entities:** `11508` | **`RELATES_TO` Fact Edges:** `9080`
```text
================================================================================
 Domain: web-cms  (Manuals Graph: `web_cms` | Isolated Memory Graph: `web_cms__memory` [7 experience(s)])
--------------------------------------------------------------------------------
  Manual Subfolder               | Files | Total Chunks | Ingested in DB
  ----------------------------------------------------------------------
  Astro-Cloudinary               |     3 |         2891 |         0/2891
  Full-Strapi-LLM                |     3 |         1626 |      1625/1626
  Imagekit-Plugin                |     2 |           20 |          20/20
  Paypal-SDK-REST-API            |     1 |            7 |            7/7
  Sanity-LLMS                    |     9 |         4994 |         0/4994
  turso-database                 |    22 |          252 |        252/252
================================================================================
```

## Gate 2: Per-Manual Grounded Hybrid Retrieval Probes
- **Astro-Cloudinary** (`0/2891` chunks): `PENDING INGESTION` (skipped probe)
- **Full-Strapi-LLM** (`1625/1626` chunks): **`PASS`** (retrieved `5` facts, matched keywords=['strapi', 'content', 'api'])
- **Imagekit-Plugin** (`20/20` chunks): **`PASS`** (retrieved `5` facts, matched keywords=['imagekit', 'strapi', 'plugins'])
- **Paypal-SDK-REST-API** (`7/7` chunks): **`PASS`** (retrieved `5` facts, matched keywords=['order'])
- **Sanity-LLMS** (`0/4994` chunks): `PENDING INGESTION` (skipped probe)
- **turso-database** (`252/252` chunks): **`PASS`** (retrieved `5` facts, matched keywords=['io', 'page'])

## Gate 4: Cross-Domain Zero-Leakage Check
- **`adk-cli`**: **`FAIL`** (manual episodes=`0`, web-cms memory leakage=`True`)
- **`3d-modeling`**: **`PASS`** (manual episodes=`0`, web-cms memory leakage=`False`)

## Overall Verdict: **FAIL (1 Failure(s))**