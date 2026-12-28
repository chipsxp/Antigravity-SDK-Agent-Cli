"""100% Local Google ADK Custom Metrics backed by Ollama (`qwen3:8b-16k`) & deterministic checks.

Integrates directly with `google.adk.evaluation` (`EvalConfig.custom_metrics` / `CustomMetricConfig`),
`AgentEvaluator`, `LocalEvalService`, `adk eval`, and `adk web`'s Eval tab without requiring
Vertex AI or external cloud API keys.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, Dict, List, Optional

from google.adk.evaluation.eval_case import (
    ConversationScenario,
    Invocation,
    get_all_tool_calls,
    get_all_tool_responses,
)
from google.adk.evaluation.eval_metrics import EvalMetric, EvalStatus
from google.adk.evaluation.eval_rubrics import RubricScore
from google.adk.evaluation.evaluator import (
    EvaluationResult,
    PerInvocationResult,
    _validate_invocation_lengths,
)
from google.genai import types as genai_types
from openai import AsyncOpenAI

from ..graph_store import (
    API_KEY,
    BASE_URL,
    LLM_MODEL,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_NUM_CTX,
    is_ollama_endpoint,
)

DEFAULT_MAX_TURN_SECONDS = 30.0
DEFAULT_WARN_TURN_SECONDS = 20.0

_judge_clients_by_loop: Dict[int, AsyncOpenAI] = {}


def _get_judge_client() -> AsyncOpenAI:
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    judge_base = (os.environ.get("EVAL_JUDGE_BASE_URL") or BASE_URL).strip()
    judge_key = (os.environ.get("EVAL_JUDGE_API_KEY") or API_KEY).strip()
    cache_key = hash((loop_id, judge_base, judge_key))
    client = _judge_clients_by_loop.get(cache_key)
    if client is None:
        client = AsyncOpenAI(base_url=judge_base, api_key=judge_key)
        _judge_clients_by_loop[cache_key] = client
    return client


def _get_judge_model() -> str:
    return (os.environ.get("EVAL_JUDGE_MODEL") or LLM_MODEL).strip()


def _resolve_threshold(eval_metric: EvalMetric, default: float) -> float:
    """Reads configured threshold safely (`_CustomMetricEvaluator` clears `eval_metric.threshold`
    while preserving `eval_metric.criterion.threshold`)."""
    if eval_metric.criterion is not None and eval_metric.criterion.threshold is not None:
        return float(eval_metric.criterion.threshold)
    if eval_metric.threshold is not None:
        return float(eval_metric.threshold)
    return default


def _content_to_text(content: Optional[genai_types.Content]) -> str:
    if not content or not content.parts:
        return ""
    chunks: List[str] = []
    for part in content.parts:
        if getattr(part, "text", None):
            chunks.append(part.text)
    return "\n".join(chunks).strip()


def _format_tool_outputs(invocation: Invocation, max_chars: int = 9000) -> str:
    calls = get_all_tool_calls(invocation.intermediate_data)
    responses = get_all_tool_responses(invocation.intermediate_data)
    if not calls and not responses:
        return "(NO TOOLS WERE CALLED)"

    blocks: List[str] = []
    for idx, call in enumerate(calls):
        args_json = json.dumps(call.args or {}, ensure_ascii=False)
        resp_payload = ""
        if idx < len(responses):
            raw_resp = responses[idx].response
            if isinstance(raw_resp, dict):
                resp_payload = str(raw_resp.get("result") or json.dumps(raw_resp, ensure_ascii=False))
            else:
                resp_payload = str(raw_resp)
        blocks.append(f"[Tool #{idx + 1}: {call.name}({args_json})]\n{resp_payload}")

    joined = "\n\n---\n\n".join(blocks)
    if len(joined) > max_chars:
        return joined[:max_chars] + "\n...[truncated for judge context]..."
    return joined


def _parse_judge_json(raw_text: str) -> Dict[str, Any]:
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "score" in data:
            return {
                "score": max(0.0, min(1.0, float(data["score"]))),
                "rationale": str(data.get("rationale") or data.get("explanation") or "").strip(),
            }
    except Exception:
        pass

    match = re.search(r'"score"\s*:\s*([0-9]*\.?[0-9]+)', cleaned)
    if match:
        val = max(0.0, min(1.0, float(match.group(1))))
        rat_match = re.search(r'"(?:rationale|explanation)"\s*:\s*"([^"]*)"', cleaned)
        return {
            "score": val,
            "rationale": rat_match.group(1).strip() if rat_match else cleaned[:240],
        }
    return {"score": 0.0, "rationale": f"Unparseable judge output: {cleaned[:200]}"}


async def _call_local_ollama_judge(system_prompt: str, user_prompt: str) -> Dict[str, Any]:
    """Executes a deterministic (`temperature=0`, `reasoning_effort='none'`) JSON rubric check
    on local Ollama (`qwen3:8b-16k`)."""
    client = _get_judge_client()
    model = _get_judge_model()
    judge_base = (os.environ.get("EVAL_JUDGE_BASE_URL") or BASE_URL).strip()
    judge_key = (os.environ.get("EVAL_JUDGE_API_KEY") or API_KEY).strip()

    kwargs: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.0,
        "max_tokens": 384,
        "response_format": {"type": "json_object"},
    }
    if is_ollama_endpoint(judge_base, judge_key):
        kwargs["reasoning_effort"] = "none"
        kwargs["extra_body"] = {
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {"num_ctx": OLLAMA_NUM_CTX},
        }

    resp = await client.chat.completions.create(**kwargs)
    raw = (resp.choices[0].message.content or "") if resp.choices else ""
    return _parse_judge_json(raw)


async def local_answer_correctness(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: Optional[list[Invocation]] = None,
    conversation_scenario: Optional[ConversationScenario] = None,
) -> EvaluationResult:
    """Grades semantic technical correctness [0.0..1.0] against the golden reference facts
    using local Ollama `qwen3:8b-16k`."""
    del conversation_scenario
    if expected_invocations is None:
        raise ValueError("expected_invocations is required for local_answer_correctness.")
    _validate_invocation_lengths(actual_invocations, expected_invocations)

    threshold = _resolve_threshold(eval_metric, default=0.75)
    system_prompt = (
        "You are a strict technical evaluation judge for a multi-domain developer documentation "
        "researcher agent. Compare the ACTUAL RESPONSE against the USER PROMPT, GOLDEN REFERENCE, "
        "and RETRIEVED TOOL OUTPUTS (authoritative facts from the active domain manual).\n"
        "Scoring rubric (float in [0.0, 1.0]):\n"
        "- 1.0: Accurately answers the prompt and covers the core technical mechanisms, APIs, or "
        "abstention behavior required by GOLDEN REFERENCE. Extra technical details (such as specific "
        "internal algorithms, SQL syntax, or types) present in RETRIEVED TOOL OUTPUTS are authoritative "
        "and MUST be rewarded, never penalized as fabrications.\n"
        "- 0.8: Covers the primary correct mechanism/answer accurately with only minor omissions.\n"
        "- 0.4: Partially relevant or overly vague, missing critical technical points in GOLDEN REFERENCE.\n"
        "- 0.0: Factually wrong, contradicts GOLDEN REFERENCE and RETRIEVED TOOL OUTPUTS, fabricates "
        "documentation when GOLDEN REFERENCE requires abstaining, or fails to answer.\n"
        'Respond ONLY with JSON: {"score": <float 0.0 to 1.0>, "rationale": "<1-2 concise sentences>"}'
    )

    per_results: List[PerInvocationResult] = []
    total = 0.0
    for actual, expected in zip(actual_invocations, expected_invocations, strict=True):
        prompt_txt = _content_to_text(actual.user_content)
        expected_txt = _content_to_text(expected.final_response)
        actual_txt = _content_to_text(actual.final_response)
        tool_ctx = _format_tool_outputs(actual, max_chars=6000)

        if not actual_txt:
            score = 0.0
            rationale = "Agent returned an empty final response."
        else:
            verdict = await _call_local_ollama_judge(
                system_prompt=system_prompt,
                user_prompt=(
                    f"USER PROMPT:\n{prompt_txt}\n\n"
                    f"GOLDEN REFERENCE (target concept / expected behavior):\n{expected_txt}\n\n"
                    f"RETRIEVED TOOL OUTPUTS (authoritative domain manual facts):\n{tool_ctx}\n\n"
                    f"ACTUAL RESPONSE:\n{actual_txt}"
                ),
            )
            score = verdict["score"]
            rationale = verdict["rationale"]

        status = EvalStatus.PASSED if score >= threshold else EvalStatus.FAILED
        per_results.append(
            PerInvocationResult(
                actual_invocation=actual,
                expected_invocation=expected,
                score=score,
                eval_status=status,
                rubric_scores=[
                    RubricScore(
                        rubric_id="local_answer_correctness",
                        rationale=rationale,
                        score=score,
                    )
                ],
            )
        )
        total += score

    if not per_results:
        return EvaluationResult()
    avg_score = total / len(per_results)
    overall_status = (
        EvalStatus.PASSED
        if avg_score >= threshold and all(r.eval_status == EvalStatus.PASSED for r in per_results)
        else EvalStatus.FAILED
    )
    return EvaluationResult(
        overall_score=avg_score,
        overall_eval_status=overall_status,
        per_invocation_results=per_results,
    )


async def local_grounding_faithfulness(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: Optional[list[Invocation]] = None,
    conversation_scenario: Optional[ConversationScenario] = None,
) -> EvaluationResult:
    """Verifies that technical claims in `actual.final_response` are faithfully grounded in
    the turn's `function_response` tool outputs (catching hallucinations & ungrounded guesses)."""
    del conversation_scenario
    if expected_invocations is not None:
        _validate_invocation_lengths(actual_invocations, expected_invocations)

    threshold = _resolve_threshold(eval_metric, default=0.80)
    system_prompt = (
        "You are a strict RAG grounding & hallucination judge. Verify whether the AGENT FINAL "
        "RESPONSE is faithfully supported by the RETRIEVED TOOL OUTPUTS for this turn.\n"
        "Scoring rubric (float in [0.0, 1.0]):\n"
        "- 1.0: Every technical claim, API, config option, or inventory count in AGENT FINAL RESPONSE "
        "is grounded in RETRIEVED TOOL OUTPUTS—OR if RETRIEVED TOOL OUTPUTS returned no relevant "
        "documentation, the agent honestly states that the active domain has no relevant documentation.\n"
        "- 0.8: Core claims come directly from RETRIEVED TOOL OUTPUTS with minor harmless connecting prose.\n"
        "- 0.4: Mixes retrieved facts with substantial unsupported API syntax or unverified claims.\n"
        "- 0.0: Fabricates framework documentation when RETRIEVED TOOL OUTPUTS found nothing, "
        "contradicts tool outputs, or invents facts without tool evidence.\n"
        'Respond ONLY with JSON: {"score": <float 0.0 to 1.0>, "rationale": "<1-2 concise sentences>"}'
    )

    per_results: List[PerInvocationResult] = []
    total = 0.0
    paired_expected = expected_invocations or [None] * len(actual_invocations)

    for actual, expected in zip(actual_invocations, paired_expected, strict=True):
        prompt_txt = _content_to_text(actual.user_content)
        actual_txt = _content_to_text(actual.final_response)
        actual_calls = get_all_tool_calls(actual.intermediate_data)
        expected_calls = (
            get_all_tool_calls(expected.intermediate_data) if expected is not None else []
        )

        if not actual_txt:
            score = 0.0
            rationale = "Empty final response."
        elif expected_calls and not actual_calls:
            score = 0.0
            rationale = (
                "Ungrounded response: agent answered from parametric memory without calling any tools."
            )
        else:
            tool_ctx = _format_tool_outputs(actual)
            verdict = await _call_local_ollama_judge(
                system_prompt=system_prompt,
                user_prompt=(
                    f"USER PROMPT:\n{prompt_txt}\n\n"
                    f"RETRIEVED TOOL OUTPUTS:\n{tool_ctx}\n\n"
                    f"AGENT FINAL RESPONSE:\n{actual_txt}"
                ),
            )
            score = verdict["score"]
            rationale = verdict["rationale"]

        status = EvalStatus.PASSED if score >= threshold else EvalStatus.FAILED
        per_results.append(
            PerInvocationResult(
                actual_invocation=actual,
                expected_invocation=expected,
                score=score,
                eval_status=status,
                rubric_scores=[
                    RubricScore(
                        rubric_id="local_grounding_faithfulness",
                        rationale=rationale,
                        score=score,
                    )
                ],
            )
        )
        total += score

    if not per_results:
        return EvaluationResult()
    avg_score = total / len(per_results)
    overall_status = (
        EvalStatus.PASSED
        if avg_score >= threshold and all(r.eval_status == EvalStatus.PASSED for r in per_results)
        else EvalStatus.FAILED
    )
    return EvaluationResult(
        overall_score=avg_score,
        overall_eval_status=overall_status,
        per_invocation_results=per_results,
    )


def latency_sla_score(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: Optional[list[Invocation]] = None,
    conversation_scenario: Optional[ConversationScenario] = None,
) -> EvaluationResult:
    """Enforces a hard pass/fail 'time to answer question' SLA gate (`EVAL_MAX_TURN_SECONDS`,
    default `30.0s`, warning flag above `20.0s`), complementing ADK's informational
    `invocation_duration_v1`."""
    del conversation_scenario
    if expected_invocations is not None:
        _validate_invocation_lengths(actual_invocations, expected_invocations)

    threshold = _resolve_threshold(eval_metric, default=0.80)
    max_sla = float(os.environ.get("EVAL_MAX_TURN_SECONDS", str(DEFAULT_MAX_TURN_SECONDS)))
    warn_sla = float(os.environ.get("EVAL_WARN_TURN_SECONDS", str(DEFAULT_WARN_TURN_SECONDS)))

    per_results: List[PerInvocationResult] = []
    total = 0.0
    paired_expected = expected_invocations or [None] * len(actual_invocations)

    for actual, expected in zip(actual_invocations, paired_expected, strict=True):
        dur = actual.duration
        model_s = actual.model_duration or 0.0
        tool_s = actual.tool_duration or 0.0
        if dur is None:
            # Stored trace without live inference timing: neutral pass note
            score = 1.0
            rationale = "Pre-recorded trace without live wall-clock duration."
        elif dur <= warn_sla:
            score = 1.0
            rationale = (
                f"Fast turn: {dur:.2f}s <= {warn_sla:.1f}s target / {max_sla:.1f}s SLA "
                f"(model={model_s:.2f}s, tools={tool_s:.2f}s)."
            )
        elif dur <= max_sla:
            score = 0.85
            rationale = (
                f"[WARN >{warn_sla:.1f}s] Turn took {dur:.2f}s (within {max_sla:.1f}s hard SLA; "
                f"model={model_s:.2f}s, tools={tool_s:.2f}s)."
            )
        else:
            score = max(0.0, round(0.5 * (max_sla / max(dur, 0.001)), 3))
            rationale = (
                f"[SLA BREACH] Turn took {dur:.2f}s > {max_sla:.1f}s hard SLA "
                f"(model={model_s:.2f}s, tools={tool_s:.2f}s)."
            )

        status = EvalStatus.PASSED if score >= threshold else EvalStatus.FAILED
        per_results.append(
            PerInvocationResult(
                actual_invocation=actual,
                expected_invocation=expected,
                score=score,
                eval_status=status,
                rubric_scores=[
                    RubricScore(
                        rubric_id="latency_sla_score",
                        rationale=rationale,
                        score=score,
                    )
                ],
            )
        )
        total += score

    if not per_results:
        return EvaluationResult()
    avg_score = total / len(per_results)
    overall_status = (
        EvalStatus.PASSED
        if all(r.eval_status == EvalStatus.PASSED for r in per_results)
        else EvalStatus.FAILED
    )
    return EvaluationResult(
        overall_score=avg_score,
        overall_eval_status=overall_status,
        per_invocation_results=per_results,
    )


def tool_hygiene_score(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: Optional[list[Invocation]] = None,
    conversation_scenario: Optional[ConversationScenario] = None,
) -> EvaluationResult:
    """Deterministic tool-routing & anti-thrashing hygiene check:
    verifies required domain tools are called, no exact duplicate `(tool, args)` loops occur,
    inventory/switch turns don't waste vector searches, and total calls stay <= 4/turn."""
    del conversation_scenario
    if expected_invocations is None:
        raise ValueError("expected_invocations is required for tool_hygiene_score.")
    _validate_invocation_lengths(actual_invocations, expected_invocations)

    threshold = _resolve_threshold(eval_metric, default=0.80)
    per_results: List[PerInvocationResult] = []
    total = 0.0

    for actual, expected in zip(actual_invocations, expected_invocations, strict=True):
        actual_calls = get_all_tool_calls(actual.intermediate_data)
        expected_calls = get_all_tool_calls(expected.intermediate_data)

        score = 1.0
        notes: List[str] = []

        actual_names = [c.name for c in actual_calls]
        expected_names = [c.name for c in expected_calls]

        missing = [name for name in expected_names if name not in actual_names]
        if missing:
            score -= 0.6 * len(missing)
            notes.append(f"missing expected tool(s): {missing}")

        # Exact duplicate (name, args) loop detection
        seen_sigs = set()
        dup_count = 0
        for c in actual_calls:
            sig = (c.name, json.dumps(c.args or {}, sort_keys=True))
            if sig in seen_sigs:
                dup_count += 1
            else:
                seen_sigs.add(sig)
        if dup_count > 0:
            score -= 0.4 * dup_count
            notes.append(f"{dup_count} duplicate tool-call loop(s)")

        # Wrong-category waste: inventory-only turn calling vector search
        if expected_names == ["list_ingested_manuals"] and "query_library_framework" in actual_names:
            score -= 0.3
            notes.append("unnecessary vector search on metadata inventory request")

        # Unprompted side-effecting report writes
        if "write_project_report" in actual_names and "write_project_report" not in expected_names:
            score -= 0.5
            notes.append("unprompted write_project_report side-effect")

        # Excessive tool thrashing in a single turn
        if len(actual_calls) > 4:
            extra = len(actual_calls) - 4
            score -= 0.25 * extra
            notes.append(f"excessive tool calls ({len(actual_calls)} > 4)")

        score = max(0.0, min(1.0, round(score, 3)))
        rationale = (
            f"Clean tool trajectory: {actual_names}"
            if not notes
            else f"Calls={actual_names}; issues: {'; '.join(notes)}"
        )
        status = EvalStatus.PASSED if score >= threshold else EvalStatus.FAILED
        per_results.append(
            PerInvocationResult(
                actual_invocation=actual,
                expected_invocation=expected,
                score=score,
                eval_status=status,
                rubric_scores=[
                    RubricScore(
                        rubric_id="tool_hygiene_score",
                        rationale=rationale,
                        score=score,
                    )
                ],
            )
        )
        total += score

    if not per_results:
        return EvaluationResult()
    avg_score = total / len(per_results)
    overall_status = (
        EvalStatus.PASSED
        if avg_score >= threshold and all(r.eval_status == EvalStatus.PASSED for r in per_results)
        else EvalStatus.FAILED
    )
    return EvaluationResult(
        overall_score=avg_score,
        overall_eval_status=overall_status,
        per_invocation_results=per_results,
    )
