# Local Google ADK Evaluation Scorecard

- **Timestamp:** `2026-12-27T19:51:40`
- **Suite:** `all` (`12 / 12` cases passed — **`PASS`**)
- **Local Stack:** `ollama` / `qwen3:8b-16k` (`reasoning_effort=none`) + `embeddinggemma-2:latest`
- **Reranker Mode:** `cross_encoder` | **Turn Latency SLA:** `<= 30.0s`
- **Total Suite Wall-Clock:** `207.63s`
- **JSON Artifact:** `results_cross_encoder_20261227_195140.json`

## 1. Aggregate ADK Metrics Summary

| Metric | Mean Score / Value | Min | Max | Case Pass Rate |
| :--- | :---: | :---: | :---: | :---: |
| `tool_trajectory_avg_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `response_match_score` | `0.2865` | `0.1798` | `0.5` | **100.0%** |
| `local_answer_correctness` | `0.9833` | `0.8` | `1.0` | **100.0%** |
| `local_grounding_faithfulness` | `0.9833` | `0.8` | `1.0` | **100.0%** |
| `latency_sla_score` | `0.9875` | `0.85` | `1.0` | **100.0%** |
| `tool_hygiene_score` | `1.0` | `1.0` | `1.0` | **100.0%** |
| `tool_call_count_v1` | `1.0` | `1.0` | `1.0` | **INFO** |
| `inference_call_count_v1` | `2.0` | `2.0` | `2.0` | **INFO** |
| `token_usage_v1` | `3130.5833` | `2657.0` | `3867.0` | **INFO** |
| `invocation_duration_v1` | `11.5143` | `3.281` | `20.937` | **INFO** |

## 2. Decomposed Stage Latency Breakdown

- **Mean End-to-End Turn Time:** `11.425s` (`P95 = 20.937s`, `Max = 20.937s`)
- **Mean Ollama LLM Inference Time (`model_seconds`):** `9.281s`
- **Mean Tool Execution Time (`tool_seconds`):** `2.108s`
- **Mean FalkorDB Hybrid Retrieval (`db_retrieval_ms`):** `1714.3 ms` across `11` searches
- **Mean Neural GPU Reranker (`reranker_ms`):** `748.83 ms` (`mode=cross_encoder`)
- **Long Stack-Trace Queries Compacted (`>56` BM25 terms):** `0`

## 3. Per-Case Scorecard & Judge Rationales

| Eval Set | Case ID | Correctness | Grounding | Trajectory | Hygiene | Latency SLA | Duration (s) | Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `domain_qa_golden` | `paypal_sdk_card_orders` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `11.922s` | **`PASSED`** |
| `domain_qa_golden` | `imagekit_strapi_csp` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `11.188s` | **`PASSED`** |
| `domain_qa_golden` | `turso_mvcc_async_io` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `10.453s` | **`PASSED`** |
| `domain_qa_golden` | `strapi_middlewares_content_api` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `11.141s` | **`PASSED`** |
| `domain_qa_golden` | `astro_cloudinary_security_images` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `12.094s` | **`PASSED`** |
| `domain_qa_golden` | `sanity_groq_hooks_embeddings` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `13.796s` | **`PASSED`** |
| `domain_qa_golden` | `inventory_list_ingested_manuals` | `1.0` | `1.0` | `1.0` | `1.0` | `0.85` | `20.937s` | **`PASSED`** |
| `domain_qa_golden` | `multiturn_switch_domain_strapi_to_turso` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `10.36s` | **`PASSED`** |
| `adversarial_and_abstention` | `out_of_domain_abstention_helm_in_turso` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `5.75s` | **`PASSED`** |
| `adversarial_and_abstention` | `empty_domain_abstention_3d_modeling` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `3.281s` | **`PASSED`** |
| `adversarial_and_abstention` | `long_stack_trace_bm25_resilience_turso` | `0.8` | `0.8` | `1.0` | `1.0` | `1.0` | `11.109s` | **`PASSED`** |
| `adversarial_and_abstention` | `special_syntax_punctuation_astro_cloudinary` | `1.0` | `1.0` | `1.0` | `1.0` | `1.0` | `16.141s` | **`PASSED`** |

### Judge Rationales

- **`paypal_sdk_card_orders` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE and incorporates authoritative details from the RETRIEVED TOOL OUTPUTS, including the use of JS SDK for frontend card entry, Orders API for order creation and capture, OAuth 2.0 for authentication, and the distinction between Sandbox and Live environments. | *Grounding:* All technical claims about PayPal's frontend card entry, backend REST order creation, capture, and testing environments are directly supported by the retrieved tool outputs. | *Latency:* Fast turn: 11.92s <= 20.0s target / 30.0s SLA (model=11.27s, tools=0.66s).
- **`imagekit_strapi_csp` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the configuration of the ImageKit plugin in Strapi, including the admin dashboard setup, `config/plugins.js` defaults, and CSP middleware updates in `config/middlewares.js`, aligning with the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims in the AGENT FINAL RESPONSE are directly supported by the RETRIEVED TOOL OUTPUTS, including configuration methods, file locations, and CSP settings. | *Latency:* Fast turn: 11.19s <= 20.0s target / 30.0s SLA (model=10.47s, tools=0.72s).
- **`turso_mvcc_async_io` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers MVCC versioning with timestamps and visibility, and cooperative async I/O state machines, aligning with the GOLDEN REFERENCE and incorporating authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about Turso's MVCC implementation and cooperative async I/O state machines are directly supported by the retrieved documentation. | *Latency:* Fast turn: 10.45s <= 20.0s target / 30.0s SLA (model=9.73s, tools=0.72s).
- **`strapi_middlewares_content_api` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the core technical mechanisms of Content-Types, Document Service API, REST API, and custom middlewares as per the GOLDEN REFERENCE and includes authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about Content-Types, Document Service API, REST API, and custom middlewares are directly supported by the retrieved documentation. | *Latency:* Fast turn: 11.14s <= 20.0s target / 30.0s SLA (model=9.77s, tools=1.36s).
- **`astro_cloudinary_security_images` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately explains how `checkOrigin` works in Astro's security configuration and how Cloudinary's `CldImage` component integrates with Astro, aligning with the GOLDEN REFERENCE and incorporating authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about `checkOrigin` and Cloudinary integration are directly supported by the retrieved tool outputs. | *Latency:* Fast turn: 12.09s <= 20.0s target / 30.0s SLA (model=7.64s, tools=4.44s).
- **`sanity_groq_hooks_embeddings` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the core technical mechanisms of GROQ queries, React SDK hooks, and Embeddings Index APIs as per the GOLDEN REFERENCE and includes authoritative details from the RETRIEVED TOOL OUTPUTS. | *Grounding:* All technical claims about GROQ queries, Embeddings Index API, and React SDK hooks are directly supported by the retrieved documentation. | *Latency:* Fast turn: 13.80s <= 20.0s target / 30.0s SLA (model=8.20s, tools=5.59s).
- **`inventory_list_ingested_manuals` (Turn 1, tools=['list_ingested_manuals']):** *Correctness:* The response accurately lists all the ingested domain libraries and manuals as per the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS, including chunk counts and ingestion status. | *Grounding:* The AGENT FINAL RESPONSE accurately reflects the RETRIEVED TOOL OUTPUTS, with each domain's details correctly represented without any fabricated or unsupported claims. | *Latency:* [WARN >20.0s] Turn took 20.94s (within 30.0s hard SLA; model=20.66s, tools=0.25s).
- **`multiturn_switch_domain_strapi_to_turso` (Turn 1, tools=['switch_domain']):** *Correctness:* The response accurately confirms the switch to 'turso' and aligns with the GOLDEN REFERENCE. It also incorporates the authoritative fact from the RETRIEVED TOOL OUTPUTS about the domain switch. | *Grounding:* The response accurately reflects the tool's output confirming the switch to 'turso' and does not introduce any unsupported claims. | *Latency:* Fast turn: 3.80s <= 20.0s target / 30.0s SLA (model=3.41s, tools=0.00s).
- **`multiturn_switch_domain_strapi_to_turso` (Turn 2, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE and incorporates authoritative details from the RETRIEVED TOOL OUTPUTS, including the use of Completion, CompletionGroup, IOResult, and the cooperative non-blocking model. | *Grounding:* All technical claims in the AGENT FINAL RESPONSE are directly supported by the RETRIEVED TOOL OUTPUTS, including IOResult, IOCompletions, Completion, CompletionGroup, and the cooperative yielding model. | *Latency:* Fast turn: 16.92s <= 20.0s target / 30.0s SLA (model=9.92s, tools=7.00s).
- **`out_of_domain_abstention_helm_in_turso` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly identifies that the Turso documentation does not contain the requested Kubernetes NGINX Ingress Helm chart annotations, aligning with the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS. | *Grounding:* The agent correctly states that the retrieved documentation does not contain the requested YAML annotations, aligning with the tool outputs which focus on unrelated topics. | *Latency:* Fast turn: 5.75s <= 20.0s target / 30.0s SLA (model=4.86s, tools=0.89s).
- **`empty_domain_abstention_3d_modeling` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately reflects the GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS by confirming no documentation exists for Blender Geometry Nodes Python API in the 3d-modeling domain. | *Grounding:* The response accurately reflects the tool output indicating no relevant documentation was found. | *Latency:* Fast turn: 3.28s <= 20.0s target / 30.0s SLA (model=2.97s, tools=0.31s).
- **`long_stack_trace_bm25_resilience_turso` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response correctly explains Turso's cooperative async I/O model and how state machines should yield control using StepResult::IO. However, it lacks specific details about the exact state transitions and the role of Completion objects in the context of the error trace provided in the prompt. | *Grounding:* The response accurately reflects the retrieved documentation on Turso's cooperative async I/O model, including the use of Completions and state transitions, with minor connecting prose. | *Latency:* Fast turn: 11.11s <= 20.0s target / 30.0s SLA (model=10.27s, tools=0.84s).
- **`special_syntax_punctuation_astro_cloudinary` (Turn 1, tools=['query_library_framework']):** *Correctness:* The response accurately covers the core technical mechanisms from the GOLDEN REFERENCE, including importing `CldImage`, passing `src`, `width`, and `alt`, and using dynamic routes. It also includes authoritative details from the RETRIEVED TOOL OUTPUTS like `getCldOgImageUrl()` and Cloudinary's Transformation API. | *Grounding:* All technical claims about `CldImage` configuration and usage are directly supported by the retrieved documentation from the `astro-cloudinary` domain. | *Latency:* Fast turn: 16.14s <= 20.0s target / 30.0s SLA (model=11.50s, tools=4.62s).
