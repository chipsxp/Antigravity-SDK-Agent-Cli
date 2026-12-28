# 100% Local / Offline Google ADK Evaluation (`LocalEvalService` + Local Ollama Judge)

Use this reference when evaluating an ADK agent completely locally (for example, backed by Ollama `http://localhost:11434/v1` and a local database such as FalkorDB / Neo4j Community) with **zero Vertex AI or cloud API keys**.

---

## 1. Prerequisites & Package Dependencies

Even when running 100% offline custom metrics, `google.adk.evaluation.metric_evaluator_registry` imports `pandas`, `tabulate`, and `vertexai` at module load time. Include `google-adk[eval]` in your `dev` dependency group in `pyproject.toml` and run `uv sync`:

```toml
[dependency-groups]
dev = [
    "pytest>=9.0.2,<10.0.0",
    "pytest-asyncio>=1.0.0,<2.0.0",
    "google-adk[eval]>=2.0.0,<3.0.0",
]
```

Ensure `app/agent.py` exports `app = App(root_agent=root_agent, name="app")` matching the `app/` directory name.

---

## 2. Two-Layer Local Evaluation Architecture

Because ADK creates a fresh `InMemorySessionService` session per `EvalCase`, combine two complementary layers:

1. **Layer 1 — Native ADK `.evalset.json` + `EvalConfig` (`tests/eval/` + `app/eval/custom_metrics.py`):**
   - Evaluates single-turn and multi-turn conversational Q&A, tool routing/trajectories, semantic answer correctness, RAG grounding faithfulness, unanswerable/out-of-domain abstention, and per-turn latency SLAs.
   - Syncing `.evalset.json` and `test_config.json` into `<agents_dir>/<app_name>/` (e.g., `app/`) and passing `LocalEvalSetResultsManager(str(PROJECT_ROOT))` makes every suite and run history visible inside `uv run adk web`'s **Eval** tab.
2. **Layer 2 — Multi-Session & Concurrency `pytest` Suite (`tests/test_e2e_system_conditions.py`):**
   - Tests cross-session memory recall (e.g., Session 1 records `fixed="no"` disproven theories and `fixed="yes"` proven fixes; Session 2 verifies the agent recalls both, adopts `YES`, and warns against `NO`), `asyncio.gather` concurrent multi-domain isolation, event-loop pool rebinding, and multi-transport parity (`CLI` vs `stdio MCP` vs `ADK Web`).

---

## 3. `test_config.json` (`EvalConfig`) Pattern (Zero Cloud Metrics)

Avoid cloud-judge built-ins (`response_evaluation_score`, `final_response_match_v2`, `hallucinations_v1`, `multi_turn_task_success_v1`) when running offline. Combine offline ADK built-ins (`tool_trajectory_avg_score`, `response_match_score`, plus ADK's automatic informational `invocation_duration_v1`, `tool_call_count_v1`, `inference_call_count_v1`, `token_usage_v1`) with in-process `CustomMetricConfig` callbacks:

```json
{
  "criteria": {
    "tool_trajectory_avg_score": {
      "threshold": 0.8,
      "match_type": "ANY_ORDER",
      "ignore_args": true
    },
    "response_match_score": 0.12,
    "local_answer_correctness": 0.75,
    "local_grounding_faithfulness": 0.8,
    "latency_sla_score": 0.8,
    "tool_hygiene_score": 0.8
  },
  "custom_metrics": {
    "local_answer_correctness": {
      "code_config": {
        "name": "app.eval.custom_metrics.local_answer_correctness"
      },
      "description": "Local Ollama LLM-as-a-Judge grading semantic accuracy [0.0-1.0] against golden reference + retrieved tool outputs."
    },
    "local_grounding_faithfulness": {
      "code_config": {
        "name": "app.eval.custom_metrics.local_grounding_faithfulness"
      },
      "description": "Local Ollama RAG faithfulness judge verifying claims match function_response payloads (or honestly abstain)."
    },
    "latency_sla_score": {
      "code_config": {
        "name": "app.eval.custom_metrics.latency_sla_score"
      },
      "description": "Hard wall-clock turn SLA gate (1.0 <=20s, 0.85 warn <=30s, FAIL <0.5 >30s)."
    },
    "tool_hygiene_score": {
      "code_config": {
        "name": "app.eval.custom_metrics.tool_hygiene_score"
      },
      "description": "Deterministic tool selection, anti-duplicate-loop, and <=4 calls/turn hygiene check."
    }
  }
}
```

> **Note on Efficiency Metrics:** ADK automatically appends `invocation_duration_v1`, `tool_call_count_v1`, `inference_call_count_v1`, and `token_usage_v1` as `INFORMATIONAL` metrics. Never list them inside `criteria` with a float threshold (ADK raises `ValueError`); enforce hard latency SLAs with a custom `latency_sla_score` metric instead.

---

## 4. Critical Custom Evaluator Implementation Rules

1. **Read `eval_metric.criterion.threshold`, NOT `eval_metric.threshold`:**
   ADK's `_CustomMetricEvaluator` deep-copies `eval_metric` and sets `eval_metric.threshold = None` before calling your function, preserving the threshold on `eval_metric.criterion.threshold`:
   ```python
   def resolve_threshold(eval_metric: EvalMetric, default: float) -> float:
       if eval_metric.criterion is not None and eval_metric.criterion.threshold is not None:
           return float(eval_metric.criterion.threshold)
       if eval_metric.threshold is not None:
           return float(eval_metric.threshold)
       return default
   ```
2. **Pass Retrieved Tool Outputs to Correctness Judges:**
   Extract `get_all_tool_calls(actual.intermediate_data)` and `get_all_tool_responses(actual.intermediate_data)` and pass the retrieved `function_response` text alongside `GOLDEN REFERENCE` into `local_answer_correctness`. Otherwise, a local 8B judge will penalize authentic, detailed facts retrieved from your documentation corpus simply because they were not mentioned in a 1-sentence golden summary.
3. **Attach `RubricScore` Rationales for `adk web` & Debugging:**
   Populate `PerInvocationResult(..., rubric_scores=[RubricScore(rubric_id=eval_metric.metric_name, rationale=rationale, score=score)])` so every pass/fail explanation is persisted in JSON traces and visible in `adk web`.
4. **Loop-Keyed Judge `AsyncOpenAI` Client:**
   Cache `AsyncOpenAI` clients by `id(asyncio.get_running_loop())` so running multiple evaluations or `pytest-asyncio` tests in one process never raises `RuntimeError: Event loop is closed`.

---

## 5. Single-GPU Sequential Inference & Per-Case Session State

- **Always set `InferenceConfig(parallelism=1)` on single-GPU local Ollama:**
  `InferenceConfig.parallelism` defaults to `4` in ADK. On a single GPU, 4 concurrent requests queue inside Ollama and inflate the 4th request's `invocation.duration` by ~4x, causing false `latency_sla_score` breaches.
- **Seed per-case session state via `session_input.state`:**
  Use `EvalCase.session_input` in `.evalset.json` paired with `before_agent_callback` and `ToolContext.state` so each case starts in its target domain/configuration without extra setup turns:
  ```json
  "session_input": {
    "app_name": "app",
    "user_id": "eval_user",
    "state": {
      "active_domain": "turso"
    }
  }
  ```

---

## 6. Persisting `--compare` Regression Reports

When comparing two saved evaluation JSON artifacts (for example, `rrf` vs. GPU `cross_encoder`, or prompt/model changes):
- Persist both a console summary and a Markdown comparison report (`Aggregate Metrics`, `Decomposed Stage Latency`, `Per-Case B -> C Deltas`, and `Findings`).
- Treat small LLM-judge deltas (`|delta| <= 0.02` across ~12 cases) as `"same (within noise)"` unless confirmed across 2–3 repeat runs or a larger evalset.
