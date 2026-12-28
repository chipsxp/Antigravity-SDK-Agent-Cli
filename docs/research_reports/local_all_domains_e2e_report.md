# Local Multi-Domain End-to-End (E2E) Verification Report

- **Timestamp:** `2026-12-26T23:32:53`
- **Active Provider (`LOCAL_LLM_PROVIDER`):** `ollama` (`http://localhost:11434/v1`)
- **Local Research Model (`LOCAL_LLM_MODEL`):** `qwen3:8b-16k` (`reasoning_effort=none`)
- **Local Embedding Model (`LOCAL_EMBEDDING_MODEL`):** `embeddinggemma-2:latest` (`http://localhost:11434/v1`)
- **Mode:** `Full 5-Gate 3-Interface Suite (--full-3way)`

## Gate 1: Local Provider, FalkorDB Tuning & 6-Domain Structure Audit
- **100% Local Inference Check:** `PASS` (`qwen3:8b-16k` + `embeddinggemma-2:latest` @ `http://localhost:11434/v1`)
- **FalkorDB Large-Graph Config:** `PASS` (`TIMEOUT=60000ms`, `MAX_QUEUED_QUERIES=200`)

| Domain | Graph | Ingested / Total Chunks | Completion | Entities | Fact Edges | Memories | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`paypal-sdk`** | `paypal_sdk` | `7 / 7` | `100.00%` | `54` | `51` | `0` | **`PASS`** |
| **`imagekit`** | `imagekit` | `20 / 20` | `100.00%` | `83` | `89` | `0` | **`PASS`** |
| **`turso`** | `turso` | `252 / 252` | `100.00%` | `1,149` | `1,312` | `0` | **`PASS`** |
| **`strapi`** | `strapi` | `1626 / 1626` | `100.00%` | `3,191` | `5,421` | `0` | **`PASS`** |
| **`astro-cloudinary`** | `astro_cloudinary` | `2888 / 2891` | `99.90%` | `7,419` | `13,557` | `0` | **`PASS`** |
| **`sanity`** | `sanity` | `4991 / 4994` | `99.94%` | `7,486` | `17,109` | `0` | **`PASS`** |
| **Total (6 Domains)** | — | **`9,784 / 9,790`** | **`99.94%`** | **`19,382`** | **`37,539`** | — | — |

## Gate 2: Grounded Retrieval & Local `qwen3:8b-16k` Agent Q&A (All 6 Domains)

| Domain | Hybrid Search Latency | Facts Retrieved | Agent Q&A Latency | Answer Length | Matched Keywords | Status |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: |
| **`paypal-sdk`** | `2879 ms` | `5` | `16.8s` | `2092` chars | `paypal, card, order, sdk, api` | **`PASS`** |
| **`imagekit`** | `342 ms` | `5` | `5.1s` | `599` chars | `imagekit, strapi, plugin, security` | **`PASS`** |
| **`turso`** | `136 ms` | `5` | `20.7s` | `3053` chars | `turso, mvcc, transaction, io, state` | **`PASS`** |
| **`strapi`** | `959 ms` | `5` | `14.5s` | `2011` chars | `strapi, middleware, content, document, api` | **`PASS`** |
| **`astro-cloudinary`** | `3930 ms` | `5` | `13.3s` | `1162` chars | `astro, cloudinary, security, origin, image` | **`PASS`** |
| **`sanity`** | `4947 ms` | `5` | `20.6s` | `1729` chars | `sanity, groq, hook, document, query` | **`PASS`** |

## Gate 3: 3-Interface Parity & Dynamic `switch_domain`

| Interface / Capability | Target Domain | Latency | Output Size | Status |
| :--- | :--- | :---: | :---: | :---: |
| **1. Terminal CLI (`InMemoryRunner`)** | `strapi` | `55.8 s` | `801` chars | **`PASS`** |
| **2. MCP Server (`stdio` -> `ask_researcher`)** | `strapi` | `32.7 s` | `920` chars | **`PASS`** |
| **3. ADK Web FastAPI (`/list-apps` + `/run`)** | `strapi` | `7.9 s` | `833` chars (`apps=['app']`) | **`PASS`** |
| **4. Mid-Session `switch_domain('sanity')`** | `strapi` -> `sanity` | `12.5 s` | `1369` chars | **`PASS`** |

## Gate 4: Isolated Engineering Memory Lifecycle
- **Structured Bug/Root-Cause (`fixed='no'` -> `fixed='yes'`) Write & Recall:** `PASS` (`86.8 s`)
- **Deterministic `strapi__memory` Persistence (from Gate 3 Q&A):** `1` episode(s) verified

## Gate 5: Cross-Domain Zero-Leakage & Project Context Security
- **`3d-modeling` Empty-Graph Isolation (`0` leaked Strapi/Sanity/Turso facts):** `PASS`
- **`paypal-sdk` Cross-Graph Isolation (`0` leaked Turso MVCC / Sanity GROQ facts):** `PASS`
- **Project E2E Context Inspector (`.env` blocked, Markdown readable):** `PASS`

## Local GPU & Ollama Runtime Snapshot (Post-Run)
- **GPU (`nvidia-smi`):** `Quadro RTX 5000 with Max-Q Design, 9080 MiB, 7068 MiB, 16384 MiB`
```text
NAME                       ID              SIZE      PROCESSOR    CONTEXT    RUNNER      UNTIL               
embeddinggemma-2:latest    f4981a15b998    529 MB    100% GPU     131072     llamacpp    59 minutes from now    
qwen3:8b-16k               a7e33c9e82f6    7.5 GB    100% GPU     16384      llamacpp    59 minutes from now
```

## Final Verdict: **PASS (0 Failures)** *(Total Runtime: `306.6 s`)*