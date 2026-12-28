# ADK Evaluation Comparison: RRF vs GPU BGE Cross-Encoder

- **Generated:** `2026-12-27T20:06:54`
- **Baseline:** `latest_rrf.json` (`reranker=rrf`, `12/12` passed, run `2026-12-27T19:47:51`)
- **Candidate:** `latest_cross_encoder.json` (`reranker=cross_encoder`, `12/12` passed, run `2026-12-27T19:51:40`)
- **Stack:** `qwen3:8b-16k` + `embeddinggemma-2:latest` (100% local), SLA `<= 30.0s`

## 1. Aggregate Metrics

| Metric | Baseline | Candidate | Delta | Verdict |
| :--- | :---: | :---: | :---: | :---: |
| `tool_trajectory_avg_score` | `1.0000` | `1.0000` | `+0.0000` | same (within noise) |
| `response_match_score` | `0.2925` | `0.2865` | `-0.0060` | same (within noise) |
| `local_answer_correctness` | `0.9833` | `0.9833` | `+0.0000` | same (within noise) |
| `local_grounding_faithfulness` | `0.9667` | `0.9833` | `+0.0166` | same (within noise) |
| `latency_sla_score` | `0.9875` | `0.9875` | `+0.0000` | same (within noise) |
| `tool_hygiene_score` | `1.0000` | `1.0000` | `+0.0000` | same (within noise) |
| `tool_call_count_v1` | `1.0000` | `1.0000` | `+0.0000` | info |
| `inference_call_count_v1` | `2.0000` | `2.0000` | `+0.0000` | info |
| `token_usage_v1` | `3131.7917` | `3130.5833` | `-1.2084` | info |
| `invocation_duration_v1` | `11.1015` | `11.5143` | `+0.4128` | info |

## 2. Latency & Stage Breakdown

| Stage | Baseline | Candidate | Delta |
| :--- | :---: | :---: | :---: |
| Mean turn (s) | `10.79` | `11.43` | `+0.63` |
| P95 turn (s) | `20.89` | `20.94` | `+0.05` |
| Max turn (s) | `20.89` | `20.94` | `+0.05` |
| Mean LLM time (s) | `9.26` | `9.28` | `+0.02` |
| Mean tool time (s) | `1.50` | `2.11` | `+0.61` |
| Mean FalkorDB retrieval (ms) | `1701.94` | `1714.30` | `+12.36` |
| Mean GPU reranker (ms) | `0.00` | `748.83` | `+748.83` |

## 3. Per-Case Comparison

| Case | Correct (B → C) | Grounding (B → C) | Latency s (B → C) | Status (B → C) |
| :--- | :---: | :---: | :---: | :---: |
| `paypal_sdk_card_orders` | 1.00 → 1.00 | 1.00 → 1.00 | 11.9 → 11.9 | PASSED → PASSED |
| `imagekit_strapi_csp` | 1.00 → 1.00 | 1.00 → 1.00 | 12.2 → 11.2 | PASSED → PASSED |
| `turso_mvcc_async_io` | 1.00 → 1.00 | 1.00 → 1.00 | 9.8 → 10.5 | PASSED → PASSED |
| `strapi_middlewares_content_api` | 1.00 → 1.00 | 0.80 → 1.00 | 12.4 → 11.1 | PASSED → PASSED |
| `astro_cloudinary_security_images` | 1.00 → 1.00 | 1.00 → 1.00 | 11.4 → 12.1 | PASSED → PASSED |
| `sanity_groq_hooks_embeddings` | 1.00 → 1.00 | 1.00 → 1.00 | 13.8 → 13.8 | PASSED → PASSED |
| `inventory_list_ingested_manuals` | 1.00 → 1.00 | 1.00 → 1.00 | 20.9 → 20.9 | PASSED → PASSED |
| `multiturn_switch_domain_strapi_to_turso` | 1.00 → 1.00 | 1.00 → 1.00 | 7.1 → 10.4 | PASSED → PASSED |
| `out_of_domain_abstention_helm_in_turso` | 1.00 → 1.00 | 1.00 → 1.00 | 5.7 → 5.8 | PASSED → PASSED |
| `empty_domain_abstention_3d_modeling` | 1.00 → 1.00 | 1.00 → 1.00 | 4.0 → 3.3 | PASSED → PASSED |
| `long_stack_trace_bm25_resilience_turso` | 0.80 → 0.80 | 0.80 → 0.80 | 9.6 → 11.1 | PASSED → PASSED |
| `special_syntax_punctuation_astro_cloudinary` | 1.00 → 1.00 | 1.00 → 1.00 | 14.5 → 16.1 | PASSED → PASSED |

## 4. Findings

- Pass rate is identical (`12/12` vs `12/12`); no regressions.
- Cross-encoder grounding delta: `+0.0166`; correctness is unchanged. With only 12 cases and an LLM judge, a delta this small is within run-to-run noise.
- Cost: the cross-encoder adds about `749 ms` per search and `+0.63s` mean turn time; LLM synthesis dominates turn time either way.
- Recommendation: keep `rrf` as the default (`SEARCH_RERANKER_MODE=rrf`). Use `cross_encoder` for large or ambiguous domains (`sanity`, `astro-cloudinary`) where precision matters more than latency.
- Caveat: this is a single-run comparison. Re-run each mode 2-3 times (or add more cases per domain) before drawing a firm accuracy conclusion.
