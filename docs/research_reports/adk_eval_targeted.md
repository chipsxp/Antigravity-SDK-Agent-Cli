# Local Google ADK Evaluation Scorecard

- **Timestamp:** `2026-12-27T19:42:49`
- **Suite:** `all` (`4 / 4` cases passed — **`PASS`**)
- **Local Stack:** `ollama` / `qwen3:8b-16k` (`reasoning_effort=none`) + `embeddinggemma-2:latest`
- **Reranker Mode:** `rrf` | **Turn Latency SLA:** `<= 30.0s`
- **Total Suite Wall-Clock:** `70.75s`
- **JSON Artifact:** `results_rrf_20261227_194249.json`

## 1. Aggregate ADK Metrics Summary

| Metric | Mean Score / Value | Min | Max | Case Pass Rate |
| :--- | :---: | :---: | :---: | :---: |
| `tool_trajectory_avg_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `response_match_score` | `0.2985` | `0.2235` | `0.3438` | **100.0%** |
| `local_answer_correctness` | `0.9` | `0.8` | `1.0` | **100.0%** |
| `local_grounding_faithfulness` | `0.95` | `0.8` | `1.0` | **100.0%** |
| `latency_sla_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `tool_hygiene_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `tool_call_count_v1` | `1.0` | `1.0` | `1.0` | **INFO** |
| `inference_call_count_v1` | `2.0` | `2.0` | `2.0` | **INFO** |
| `token_usage_v1` | `3203.0` | `3080.0` | `3303.0` | **INFO** |
| `invocation_duration_v1` | `12.5235` | `9.485` | `15.531` | **INFO** |

## 2. Decomposed Stage Latency Breakdown

- **Mean End-to-End Turn Time:** `12.524s` (`P95 = 15.531s`, `Max = 15.531s`)
- **Mean Ollama LLM Inference Time (`model_seconds`):** `10.559s`
- **Mean Tool Execution Time (`tool_seconds`):** `1.848s`
- **Mean FalkorDB Hybrid Retrieval (`db_retrieval_ms`):** `1848.34 ms` across `4` searches
- **Mean Neural GPU Reranker (`reranker_ms`):** `0.0 ms` (`mode=rrf`)
- **Long Stack-Trace Queries Compacted (`>56` BM25 terms):** `0`

## 3. Per-Case Scorecard & Judge Rationales

| Eval Set | Case ID | Correctness | Grounding | Trajectory | Hygiene | Latency SLA | Duration (s) | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `domain_qa_golden` | `imagekit_strapi_csp` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `14.812s` | **`PASSED`** |
| `domain_qa_golden` | `turso_mvcc_async_io` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `10.266s` | **`PASSED`** |
| `adversarial_and_abstention` | `long_stack_trace_bm25_resilience_turso` | `0.8` | `0.8` | `1.0` | `1.0` | `1.0` | `9.485s` | **`PASSED`** |
| `adversarial_and_abstention` | `special_syntax_punctuation_astro_cloudinary` | `0.8` | `1.0` | `1.0` | `1.0` | `1.0` | `15.531s` | **`PASSED`** |

### Judge Rationales

- **`imagekit_strapi_csp` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the configuration of the ImageKit plugin in Strapi, including the use of config/plugins.js and config/middlewares.js, and correctly references the CSP directives and middleware behavior as per the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS. | *Grounding:* The AGENT FINAL RESPONSE is fully grounded in the RETRIEVED TOOL OUTPUTS, accurately reflecting the configuration steps and CSP settings for the ImageKit plugin in Strapi. | *Latency:* Fast turn: 14.81s <= 20.0s target / 30.0s SLA (model=11.98s, tools=2.45s).
- **`turso_mvcc_async_io` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers MVCC mechanisms, cooperative async I/O state machines, and includes authoritative details from the tool outputs such as Hekaton MVCC design, explicit state machines, and io.wait_for_completion. | *Grounding:* All technical claims about Turso's MVCC and async I/O are directly supported by the retrieved documentation. | *Latency:* Fast turn: 10.27s <= 20.0s target / 30.0s SLA (model=9.80s, tools=0.42s).
- **`long_stack_trace_bm25_resilience_turso` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly identifies the issue of blocking wait in the state machine and explains the need for yielding control via StepResult::IO. However, it lacks specific details about the exact mechanism of how the Completion model and state machine should advance non-blocking page reads as per the GOLDEN REFERENCE. | *Grounding:* The response correctly references Turso's cooperative async I/O model and the use of Completion objects, aligning with the retrieved documentation. However, it introduces specific code details like `StepResult::IO` and `io.wait_for_completion` without direct evidence from the tool outputs. | *Latency:* Fast turn: 9.48s <= 20.0s target / 30.0s SLA (model=9.03s, tools=0.44s).
- **`special_syntax_punctuation_astro_cloudinary` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly describes the use of `CldImage` in dynamic routes and mentions required props like `src`, `width`, and `alt`. It also references helpers like `getCldOgImageUrl()`. However, it lacks explicit mention of configuration with `PUBLIC_CLOUDINARY_CLOUD_NAME` and the core mechanism of rendering optimized images via Cloudinary. | *Grounding:* All technical claims about `CldImage` configuration and usage are directly supported by the retrieved documentation. | *Latency:* Fast turn: 15.53s <= 20.0s target / 30.0s SLA (model=11.42s, tools=4.08s).
