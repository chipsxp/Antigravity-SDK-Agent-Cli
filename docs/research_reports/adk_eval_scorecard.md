# Local Google ADK Evaluation Scorecard

- **Timestamp:** `2026-12-27T19:47:51`
- **Suite:** `all` (`12 / 12` cases passed — **`PASS`**)
- **Local Stack:** `ollama` / `qwen3:8b-16k` (`reasoning_effort=none`) + `embeddinggemma-2:latest`
- **Reranker Mode:** `rrf` | **Turn Latency SLA:** `<= 30.0s`
- **Total Suite Wall-Clock:** `200.42s`
- **JSON Artifact:** `results_rrf_20261227_194751.json`

## 1. Aggregate ADK Metrics Summary

| Metric | Mean Score / Value | Min | Max | Case Pass Rate |
| :--- | :---: | :---: | :---: | :---: |
| `tool_trajectory_avg_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `response_match_score` | `0.2925` | `0.1798` | `0.48` | **100.0%** |
| `local_answer_correctness` | `0.9833` | `0.8` | `1.0` | **100.0%** |
| `local_grounding_faithfulness` | `0.9667` | `0.8` | `1.0` | **100.0%** |
| `latency_sla_score` | `0.9875` | `0.85` | `1.0` | **100.0%** |
| `tool_hygiene_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `tool_call_count_v1` | `1.0` | `1.0` | `1.0` | **INFO** |
| `inference_call_count_v1` | `2.0` | `2.0` | `2.0` | **INFO** |
| `token_usage_v1` | `3131.7917` | `2657.0` | `3867.0` | **INFO** |
| `invocation_duration_v1` | `11.1015` | `4.015` | `20.891` | **INFO** |

## 2. Decomposed Stage Latency Breakdown

- **Mean End-to-End Turn Time:** `10.791s` (`P95 = 20.891s`, `Max = 20.891s`)
- **Mean Ollama LLM Inference Time (`model_seconds`):** `9.258s`
- **Mean Tool Execution Time (`tool_seconds`):** `1.498s`
- **Mean FalkorDB Hybrid Retrieval (`db_retrieval_ms`):** `1701.94 ms` across `11` searches
- **Mean Neural GPU Reranker (`reranker_ms`):** `0.0 ms` (`mode=rrf`)
- **Long Stack-Trace Queries Compacted (`>56` BM25 terms):** `0`

## 3. Per-Case Scorecard & Judge Rationales

| Eval Set | Case ID | Correctness | Grounding | Trajectory | Hygiene | Latency SLA | Duration (s) | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `domain_qa_golden` | `paypal_sdk_card_orders` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `11.875s` | **`PASSED`** |
| `domain_qa_golden` | `imagekit_strapi_csp` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `12.187s` | **`PASSED`** |
| `domain_qa_golden` | `turso_mvcc_async_io` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `9.828s` | **`PASSED`** |
| `domain_qa_golden` | `strapi_middlewares_content_api` | `1.0` | `0.8` | `1.0` | `1.0` | `1.0` | `12.407s` | **`PASSED`** |
| `domain_qa_golden` | `astro_cloudinary_security_images` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `11.39s` | **`PASSED`** |
| `domain_qa_golden` | `sanity_groq_hooks_embeddings` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `13.797s` | **`PASSED`** |
| `domain_qa_golden` | `inventory_list_ingested_manuals` | `1.0` | `1.0` | `1.0` | `1.0` | `0.85` | `20.891s` | **`PASSED`** |
| `domain_qa_golden` | `multiturn_switch_domain_strapi_to_turso` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `7.062s` | **`PASSED`** |
| `adversarial_and_abstention` | `out_of_domain_abstention_helm_in_turso` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `5.656s` | **`PASSED`** |
| `adversarial_and_abstention` | `empty_domain_abstention_3d_modeling` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `4.015s` | **`PASSED`** |
| `adversarial_and_abstention` | `long_stack_trace_bm25_resilience_turso` | `0.8` | `0.8` | `1.0` | `1.0` | `1.0` | `9.61s` | **`PASSED`** |
| `adversarial_and_abstention` | `special_syntax_punctuation_astro_cloudinary` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `14.5s` | **`PASSED`** |

### Judge Rationales

- **`paypal_sdk_card_orders` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE by detailing frontend card entry via PayPal JS SDK and backend REST order creation/capture via Orders API, while incorporating authoritative details from RETRIEVED TOOL OUTPUTS such as OAuth 2.0, Webhooks, and Payments API. | *Grounding:* All technical claims in the response are directly supported by the retrieved tool outputs, including the use of JavaScript SDK, Orders API, Payments API, Webhooks, and OAuth 2.0. | *Latency:* Fast turn: 11.88s <= 20.0s target / 30.0s SLA (model=11.42s, tools=0.45s).
- **`imagekit_strapi_csp` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the configuration of the ImageKit plugin in Strapi, including the use of config/plugins.js and config/middlewares.js, and correctly references the CSP directives and middleware behavior as specified in the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS. | *Grounding:* The AGENT FINAL RESPONSE is fully grounded in the RETRIEVED TOOL OUTPUTS, accurately reflecting the configuration steps and CSP settings for the ImageKit plugin in Strapi. | *Latency:* Fast turn: 12.19s <= 20.0s target / 30.0s SLA (model=11.72s, tools=0.45s).
- **`turso_mvcc_async_io` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers MVCC mechanisms, cooperative async I/O state machines, and relevant features like BEGIN CONCURRENT and checkpointing, aligning with the GOLDEN REFERENCE and incorporating authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about Turso's MVCC and async I/O are directly supported by the retrieved documentation, with no fabricated or unsupported information. | *Latency:* Fast turn: 9.83s <= 20.0s target / 30.0s SLA (model=9.41s, tools=0.42s).
- **`strapi_middlewares_content_api` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the core technical mechanisms of Content-Types, Document Service API, and custom middlewares as per the GOLDEN REFERENCE, and includes authoritative details from the RETRIEVED TOOL OUTPUTS such as the use of `strapi.documents.use()` for middlewares and the relationship between REST API and Document Service API. | *Grounding:* The response accurately reflects the retrieved tool outputs, with minor connecting prose that does not contradict the factual claims about Strapi's Document Service, REST API, and middleware registration. | *Latency:* Fast turn: 12.41s <= 20.0s target / 30.0s SLA (model=11.33s, tools=1.06s).
- **`astro_cloudinary_security_images` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately explains the use of `checkOrigin` in Astro security configuration and Cloudinary's `CldImage` component, aligns with the GOLDEN REFERENCE, and incorporates authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* The AGENT FINAL RESPONSE accurately reflects the RETRIEVED TOOL OUTPUTS regarding Astro's `checkOrigin` configuration and Cloudinary integration, with no unsupported claims or fabrications. | *Latency:* Fast turn: 11.39s <= 20.0s target / 30.0s SLA (model=7.48s, tools=3.89s).
- **`sanity_groq_hooks_embeddings` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the core technical mechanisms of GROQ queries, React SDK hooks, and Embeddings Index APIs as per the GOLDEN REFERENCE and includes authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about GROQ queries, React SDK hooks, and Embeddings Index APIs are directly supported by the retrieved documentation. | *Latency:* Fast turn: 13.80s <= 20.0s target / 30.0s SLA (model=8.88s, tools=4.92s).
- **`inventory_list_ingested_manuals` (Turn 1, tools=['list_ingested_manuals']):** *Correctness:* The response accurately lists all the ingested domain libraries and manuals as per the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS, including chunk counts and ingestion status. | *Grounding:* The AGENT FINAL RESPONSE accurately reflects the RETRIEVED TOOL OUTPUTS, with each domain's details correctly represented without fabrication or omission. | *Latency:* [WARN >20.0s] Turn took 20.89s (within 30.0s hard SLA; model=20.20s, tools=0.69s).
- **`multiturn_switch_domain_strapi_to_turso` (Turn 1, tools=['switch_domain']):** *Correctness:* The response accurately confirms the switch to 'turso' and aligns with the GOLDEN REFERENCE. It also incorporates the authoritative fact from the RETRIEVED TOOL OUTPUTS about the domain switch. | *Grounding:* The response accurately reflects the tool's output confirming the switch to 'turso' and does not introduce any unsupported claims. | *Latency:* Fast turn: 4.39s <= 20.0s target / 30.0s SLA (model=4.00s, tools=0.02s).
- **`multiturn_switch_domain_strapi_to_turso` (Turn 2, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE and incorporates all authoritative details from the RETRIEVED TOOL OUTPUTS, including the use of `Completion`, `CompletionGroup`, and the cooperative non-blocking state machine model. | *Grounding:* All technical claims in the response are directly supported by the retrieved documentation, including the use of cooperative yielding, Completion/CompletionGroup, and WAL mode. | *Latency:* Fast turn: 9.73s <= 20.0s target / 30.0s SLA (model=7.28s, tools=2.45s).
- **`out_of_domain_abstention_helm_in_turso` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly identifies that the Turso documentation does not contain information about the `cert-manager.io/cluster-issuer` annotations, aligning with the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS. | *Grounding:* The agent correctly states that the retrieved documentation does not contain the requested Kubernetes NGINX Ingress Helm chart annotations, and explains the mismatch in domain focus. | *Latency:* Fast turn: 5.66s <= 20.0s target / 30.0s SLA (model=5.22s, tools=0.42s).
- **`empty_domain_abstention_3d_modeling` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS by confirming no documentation exists for Blender Geometry Nodes Python API in the 3d-modeling domain. | *Grounding:* The response accurately reflects the tool output indicating no relevant documentation was found. | *Latency:* Fast turn: 4.01s <= 20.0s target / 30.0s SLA (model=3.70s, tools=0.31s).
- **`long_stack_trace_bm25_resilience_turso` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly identifies the issue of blocking wait in the state machine and explains the need for yielding control via StepResult::IO. However, it lacks specific details about the exact mechanism of how the Completion model and state machine should advance non-blocking page reads as per the GOLDEN REFERENCE. | *Grounding:* The response correctly references Turso's cooperative async I/O model and the use of Completion objects, aligning with the retrieved documentation. However, it introduces specific code details like `StepResult::IO` and `Completion` without direct evidence from the tool outputs, which are inferred rather than explicitly stated. | *Latency:* Fast turn: 9.61s <= 20.0s target / 30.0s SLA (model=9.14s, tools=0.45s).
- **`special_syntax_punctuation_astro_cloudinary` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately describes how `CldImage` is configured and used in dynamic routes, aligns with the GOLDEN REFERENCE, and includes authoritative details from the RETRIEVED TOOL OUTPUTS such as `getCldOgImageUrl()` and `cldAssetsLoader`. | *Grounding:* All technical claims about `CldImage` configuration and usage are directly supported by the retrieved documentation. | *Latency:* Fast turn: 14.50s <= 20.0s target / 30.0s SLA (model=10.58s, tools=3.92s).
