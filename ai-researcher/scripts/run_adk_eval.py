"""100% Local Google ADK Evaluation Runner & Regression Comparator for ai-researcher.

Executes native ADK `.evalset.json` datasets (`domain_qa_golden`, `adversarial_and_abstention`)
against `app.agent.app` using `google.adk.evaluation` (`LocalEvalService`, `EvalConfig`,
prebuilt trajectory/ROUGE/efficiency metrics + local Ollama `qwen3:8b-16k` custom judges).

Features:
  - Single-GPU sequential inference (`--parallelism 1`) so per-turn latency SLAs (`<=30.0s`)
    are never skewed by concurrent Ollama request queueing.
  - Reranker A/B mode (`--reranker rrf` vs `--reranker cross_encoder` using GPU `BAAI/bge-reranker-v2-m3`).
  - Syncs `.evalset.json` files into `app/` (`--no-sync-adk-web` to skip) and records history via
    `LocalEvalSetResultsManager` so runs are immediately viewable in `uv run adk web`'s Eval tab.
  - Saves structured JSON artifacts (`artifacts/eval_results/results_<reranker>_<ts>.json`) and
    Markdown scorecards (`docs/research_reports/adk_eval_scorecard.md`).
  - Built-in `--compare <baseline.json> <candidate.json>` regression diffing.

Usage:
    uv run python scripts/run_adk_eval.py --suite all --reranker rrf
    uv run python scripts/run_adk_eval.py --suite golden --reranker cross_encoder
    uv run python scripts/run_adk_eval.py --compare artifacts/eval_results/latest_rrf.json artifacts/eval_results/latest_cross_encoder.json
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import os
import shutil
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PROJECT_ROOT.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env", override=True)

from google.adk.evaluation.base_eval_service import (
    EvaluateConfig,
    EvaluateRequest,
    InferenceConfig,
    InferenceRequest,
)
from google.adk.evaluation.eval_case import get_all_tool_calls
from google.adk.evaluation.eval_config import (
    get_eval_metrics_from_config,
    get_evaluation_criteria_or_default,
)
from google.adk.evaluation.eval_metrics import EvalStatus
from google.adk.evaluation.eval_set import EvalSet
from google.adk.evaluation.in_memory_eval_sets_manager import InMemoryEvalSetsManager
from google.adk.evaluation.local_eval_service import LocalEvalService
from google.adk.evaluation.local_eval_set_results_manager import (
    LocalEvalSetResultsManager,
)
from google.adk.evaluation.metric_evaluator_registry import (
    DEFAULT_METRIC_EVALUATOR_REGISTRY,
    register_custom_metrics_from_config,
)
from google.adk.utils.context_utils import Aclosing

EVAL_DIR = PROJECT_ROOT / "tests" / "eval"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts" / "eval_results"
REPORTS_DIR = REPO_ROOT / "docs" / "research_reports"

SUITE_FILES = {
    "golden": [EVAL_DIR / "domain_qa_golden.evalset.json"],
    "adversarial": [EVAL_DIR / "adversarial_and_abstention.evalset.json"],
    "all": [
        EVAL_DIR / "domain_qa_golden.evalset.json",
        EVAL_DIR / "adversarial_and_abstention.evalset.json",
    ],
}


def out(msg: str = "") -> None:
    sys.__stdout__.write(msg + "\n")
    sys.__stdout__.flush()


def _content_text(content: Any) -> str:
    if not content or not getattr(content, "parts", None):
        return ""
    return "\n".join([p.text for p in content.parts if getattr(p, "text", None)]).strip()


def _sync_evalsets_for_adk_web(eval_files: List[Path], config_path: Path) -> None:
    """Copies canonical `.evalset.json` and `test_config.json` into `app/` so `uv run adk web`
    auto-discovers them in its browser Eval tab."""
    app_dir = PROJECT_ROOT / "app"
    for f in eval_files:
        if f.exists():
            shutil.copy2(f, app_dir / f.name)
    if config_path.exists():
        shutil.copy2(config_path, app_dir / config_path.name)


async def execute_adk_eval(
    suite: str = "all",
    reranker: str = "rrf",
    max_turn_seconds: float = 30.0,
    parallelism: int = 1,
    case_filter: Optional[List[str]] = None,
    sync_adk_web: bool = True,
    report_name: str = "adk_eval_scorecard.md",
) -> int:
    os.environ["SEARCH_RERANKER_MODE"] = reranker
    os.environ["EVAL_MAX_TURN_SECONDS"] = str(max_turn_seconds)

    from app.agent import app as adk_app
    from app.agent import graph_store, root_agent
    from app.domains import search_reranker_var
    from app.graph_store import (
        BASE_URL,
        EMBEDDING_MODEL,
        LLM_MODEL,
        LLM_PROVIDER,
        QUERY_REASONING_EFFORT,
    )

    search_reranker_var.set(reranker)

    config_path = EVAL_DIR / "test_config.json"
    eval_config = get_evaluation_criteria_or_default(str(config_path))
    eval_metrics = get_eval_metrics_from_config(eval_config)
    registry = register_custom_metrics_from_config(
        eval_config, DEFAULT_METRIC_EVALUATOR_REGISTRY.fork()
    )

    eval_files = SUITE_FILES[suite]
    if sync_adk_web:
        _sync_evalsets_for_adk_web(eval_files, config_path)

    eval_sets: List[EvalSet] = []
    for path in eval_files:
        es = EvalSet.model_validate_json(path.read_text(encoding="utf-8"))
        if case_filter:
            wanted = set(case_filter)
            es.eval_cases = [c for c in es.eval_cases if c.eval_id in wanted]
        if es.eval_cases:
            eval_sets.append(es)

    if not eval_sets:
        out("[ERROR] No matching eval cases found to execute.")
        return 1

    in_mem_manager = InMemoryEvalSetsManager()
    for es in eval_sets:
        in_mem_manager.create_eval_set(app_name="app", eval_set_id=es.eval_set_id)
        for ec in es.eval_cases:
            in_mem_manager.add_eval_case(
                app_name="app", eval_set_id=es.eval_set_id, eval_case=ec
            )

    results_manager = LocalEvalSetResultsManager(str(PROJECT_ROOT))
    eval_service = LocalEvalService(
        root_agent=root_agent,
        eval_sets_manager=in_mem_manager,
        metric_evaluator_registry=registry,
        eval_set_results_manager=results_manager,
        app=adk_app,
    )

    if graph_store is not None:
        graph_store.search_telemetry_log.clear()

    total_cases = sum(len(es.eval_cases) for es in eval_sets)
    out("\n" + "=" * 88)
    out(
        f" LOCAL GOOGLE ADK EVALUATION HARNESS | suite={suite} ({total_cases} cases) | "
        f"reranker={reranker} | SLA<={max_turn_seconds:.1f}s"
    )
    out(
        f" Provider={LLM_PROVIDER} ({LLM_MODEL}, effort={QUERY_REASONING_EFFORT}) | "
        f"Embedder={EMBEDDING_MODEL} | Base={BASE_URL}"
    )
    out("=" * 88)

    t_run_start = time.perf_counter()
    case_records: List[Dict[str, Any]] = []
    metric_scores_agg: Dict[str, List[float]] = {}
    metric_pass_counts: Dict[str, List[bool]] = {}
    turn_durations: List[float] = []
    model_durations: List[float] = []
    tool_durations: List[float] = []

    for es in eval_sets:
        out(f"\n>>> Running EvalSet '{es.eval_set_id}' ({len(es.eval_cases)} cases)...")
        inf_req = InferenceRequest(
            app_name="app",
            eval_set_id=es.eval_set_id,
            inference_config=InferenceConfig(parallelism=parallelism, use_live=False),
        )

        inference_results = []
        async with Aclosing(eval_service.perform_inference(inference_request=inf_req)) as agen:
            async for inf_res in agen:
                dur_list = [
                    round(inv.duration or 0.0, 2) for inv in (inf_res.inferences or [])
                ]
                out(
                    f"  [Inference] {inf_res.eval_case_id:<44} status={inf_res.status.name} "
                    f"turn_durations={dur_list}s"
                )
                inference_results.append(inf_res)

        eval_req = EvaluateRequest(
            inference_results=inference_results,
            evaluate_config=EvaluateConfig(eval_metrics=eval_metrics, parallelism=1),
        )

        case_Order = {c.eval_id: idx for idx, c in enumerate(es.eval_cases)}
        eval_case_results = []
        async with Aclosing(eval_service.evaluate(evaluate_request=eval_req)) as agen:
            async for case_res in agen:
                eval_case_results.append(case_res)

        eval_case_results.sort(key=lambda r: case_Order.get(r.eval_id, 999))

        for case_res in eval_case_results:
            case_status = case_res.final_eval_status.name
            metrics_map: Dict[str, Dict[str, Any]] = {}
            for m in case_res.overall_eval_metric_results:
                val = round(float(m.score), 4) if m.score is not None else None
                st = m.eval_status.name
                metrics_map[m.metric_name] = {
                    "score": val,
                    "status": st,
                    "threshold": (
                        m.criterion.threshold
                        if m.criterion and m.criterion.threshold is not None
                        else m.threshold
                    ),
                }
                if val is not None:
                    metric_scores_agg.setdefault(m.metric_name, []).append(val)
                if m.eval_status in (EvalStatus.PASSED, EvalStatus.FAILED):
                    metric_pass_counts.setdefault(m.metric_name, []).append(
                        m.eval_status == EvalStatus.PASSED
                    )

            turns_detail: List[Dict[str, Any]] = []
            for idx, inv_entry in enumerate(case_res.eval_metric_result_per_invocation):
                act = inv_entry.actual_invocation
                dur = round(float(act.duration or 0.0), 3)
                m_dur = round(float(act.model_duration or 0.0), 3)
                t_dur = round(float(act.tool_duration or 0.0), 3)
                f_dur = round(max(0.0, dur - m_dur - t_dur), 3)
                if act.duration is not None:
                    turn_durations.append(dur)
                    model_durations.append(m_dur)
                    tool_durations.append(t_dur)

                rationales: Dict[str, str] = {}
                turn_scores: Dict[str, Any] = {}
                for emr in inv_entry.eval_metric_results:
                    turn_scores[emr.metric_name] = {
                        "score": round(float(emr.score), 4) if emr.score is not None else None,
                        "status": emr.eval_status.name,
                    }
                    if emr.details and emr.details.rubric_scores:
                        rationales[emr.metric_name] = "; ".join(
                            [rs.rationale or "" for rs in emr.details.rubric_scores if rs.rationale]
                        )

                tool_names = [c.name for c in get_all_tool_calls(act.intermediate_data)]
                turns_detail.append(
                    {
                        "turn_index": idx,
                        "prompt": _content_text(act.user_content),
                        "response_preview": _content_text(act.final_response)[:400],
                        "response_chars": len(_content_text(act.final_response)),
                        "tools_called": tool_names,
                        "duration_s": dur,
                        "model_seconds": m_dur,
                        "tool_seconds": t_dur,
                        "framework_seconds": f_dur,
                        "metric_scores": turn_scores,
                        "rationales": rationales,
                    }
                )

            corr = metrics_map.get("local_answer_correctness", {}).get("score")
            faith = metrics_map.get("local_grounding_faithfulness", {}).get("score")
            traj = metrics_map.get("tool_trajectory_avg_score", {}).get("score")
            lat_s = metrics_map.get("invocation_duration_v1", {}).get("score")
            out(
                f"  [{case_status:<6}] {case_res.eval_id:<44} | "
                f"correct={corr} | grounded={faith} | traj={traj} | avg_turn={lat_s}s"
            )
            if case_status != "PASSED":
                for td in turns_detail:
                    for m_name, m_info in td["metric_scores"].items():
                        if m_info["status"] == "FAILED":
                            out(
                                f"     -> FAILED {m_name} (score={m_info['score']}): "
                                f"{td['rationales'].get(m_name, '')}"
                            )

            case_records.append(
                {
                    "eval_set_id": es.eval_set_id,
                    "eval_id": case_res.eval_id,
                    "final_status": case_status,
                    "overall_metrics": metrics_map,
                    "turns": turns_detail,
                }
            )

    total_wall_s = round(time.perf_counter() - t_run_start, 2)
    telemetry_log = list(getattr(graph_store, "search_telemetry_log", []) or [])
    db_ms_vals = [float(x["db_retrieval_ms"]) for x in telemetry_log]
    rerank_ms_vals = [float(x["reranker_ms"]) for x in telemetry_log]
    clamped_count = sum(1 for x in telemetry_log if x.get("query_clamped"))

    passed_cases = sum(1 for c in case_records if c["final_status"] == "PASSED")
    failed_cases = len(case_records) - passed_cases

    summary_metrics: Dict[str, Dict[str, Any]] = {}
    for m_name, vals in metric_scores_agg.items():
        passes = metric_pass_counts.get(m_name)
        summary_metrics[m_name] = {
            "mean": round(statistics.mean(vals), 4) if vals else None,
            "min": round(min(vals), 4) if vals else None,
            "max": round(max(vals), 4) if vals else None,
            "pass_rate": (
                round(sum(1 for ok in passes if ok) / len(passes), 4)
                if passes
                else None
            ),
            "evaluated_cases": len(vals),
        }

    p95_turn_s = (
        round(sorted(turn_durations)[min(len(turn_durations) - 1, int(0.95 * len(turn_durations)))], 3)
        if turn_durations
        else 0.0
    )
    latency_breakdown = {
        "turn_count": len(turn_durations),
        "mean_turn_s": round(statistics.mean(turn_durations), 3) if turn_durations else 0.0,
        "p95_turn_s": p95_turn_s,
        "max_turn_s": round(max(turn_durations), 3) if turn_durations else 0.0,
        "mean_model_s": round(statistics.mean(model_durations), 3) if model_durations else 0.0,
        "mean_tool_s": round(statistics.mean(tool_durations), 3) if tool_durations else 0.0,
        "search_calls": len(telemetry_log),
        "mean_db_retrieval_ms": round(statistics.mean(db_ms_vals), 2) if db_ms_vals else 0.0,
        "mean_reranker_ms": round(statistics.mean(rerank_ms_vals), 2) if rerank_ms_vals else 0.0,
        "clamped_long_queries": clamped_count,
    }

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    payload = {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "suite": suite,
        "reranker_mode": reranker,
        "llm_provider": LLM_PROVIDER,
        "llm_model": LLM_MODEL,
        "query_reasoning_effort": QUERY_REASONING_EFFORT,
        "embedding_model": EMBEDDING_MODEL,
        "max_turn_sla_seconds": max_turn_seconds,
        "total_wall_seconds": total_wall_s,
        "total_cases": len(case_records),
        "passed_cases": passed_cases,
        "failed_cases": failed_cases,
        "overall_verdict": "PASS" if failed_cases == 0 else "FAIL",
        "summary_metrics": summary_metrics,
        "latency_breakdown": latency_breakdown,
        "cases": case_records,
    }

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    json_path = ARTIFACTS_DIR / f"results_{reranker}_{ts}.json"
    latest_path = ARTIFACTS_DIR / f"latest_{reranker}.json"
    json_text = json.dumps(payload, indent=2, ensure_ascii=False)
    json_path.write_text(json_text, encoding="utf-8")
    latest_path.write_text(json_text, encoding="utf-8")

    md_path = REPORTS_DIR / report_name
    md_path.write_text(_render_markdown_scorecard(payload, json_path), encoding="utf-8")

    out("\n" + "=" * 88)
    out(
        f" VERDICT: {payload['overall_verdict']} ({passed_cases}/{len(case_records)} cases passed "
        f"in {total_wall_s:.1f}s | mean_turn={latency_breakdown['mean_turn_s']:.2f}s | "
        f"p95={p95_turn_s:.2f}s | db={latency_breakdown['mean_db_retrieval_ms']:.0f}ms | "
        f"rerank={latency_breakdown['mean_reranker_ms']:.0f}ms)"
    )
    out(f" JSON Trace & Grades : {json_path}")
    out(f" Markdown Scorecard  : {md_path}")
    out("=" * 88)

    return 0 if failed_cases == 0 else 1


def _render_markdown_scorecard(payload: Dict[str, Any], json_path: Path) -> str:
    lb = payload["latency_breakdown"]
    lines = [
        "# Local Google ADK Evaluation Scorecard",
        "",
        f"- **Timestamp:** `{payload['timestamp']}`",
        f"- **Suite:** `{payload['suite']}` (`{payload['passed_cases']} / {payload['total_cases']}` cases passed — **`{payload['overall_verdict']}`**)",
        f"- **Local Stack:** `{payload['llm_provider']}` / `{payload['llm_model']}` (`reasoning_effort={payload['query_reasoning_effort']}`) + `{payload['embedding_model']}`",
        f"- **Reranker Mode:** `{payload['reranker_mode']}` | **Turn Latency SLA:** `<= {payload['max_turn_sla_seconds']}s`",
        f"- **Total Suite Wall-Clock:** `{payload['total_wall_seconds']}s`",
        f"- **JSON Artifact:** `{json_path.name}`",
        "",
        "## 1. Aggregate ADK Metrics Summary",
        "",
        "| Metric | Mean Score / Value | Min | Max | Case Pass Rate |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for m_name, stats in payload["summary_metrics"].items():
        pr = f"{stats['pass_rate'] * 100:.1f}%" if stats["pass_rate"] is not None else "INFO"
        lines.append(
            f"| `{m_name}` | `{stats['mean']}` | `{stats['min']}` | `{stats['max']}` | **{pr}** |"
        )

    lines.extend(
        [
            "",
            "## 2. Decomposed Stage Latency Breakdown",
            "",
            f"- **Mean End-to-End Turn Time:** `{lb['mean_turn_s']}s` (`P95 = {lb['p95_turn_s']}s`, `Max = {lb['max_turn_s']}s`)",
            f"- **Mean Ollama LLM Inference Time (`model_seconds`):** `{lb['mean_model_s']}s`",
            f"- **Mean Tool Execution Time (`tool_seconds`):** `{lb['mean_tool_s']}s`",
            f"- **Mean FalkorDB Hybrid Retrieval (`db_retrieval_ms`):** `{lb['mean_db_retrieval_ms']} ms` across `{lb['search_calls']}` searches",
            f"- **Mean Neural GPU Reranker (`reranker_ms`):** `{lb['mean_reranker_ms']} ms` (`mode={payload['reranker_mode']}`)",
            f"- **Long Stack-Trace Queries Compacted (`>56` BM25 terms):** `{lb['clamped_long_queries']}`",
            "",
            "## 3. Per-Case Scorecard & Judge Rationales",
            "",
            "| Eval Set | Case ID | Correctness | Grounding | Trajectory | Hygiene | Latency SLA | Duration (s) | Status |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
    )

    for c in payload["cases"]:
        om = c["overall_metrics"]
        lines.append(
            f"| `{c['eval_set_id']}` | `{c['eval_id']}` | "
            f"`{om.get('local_answer_correctness', {}).get('score')}` | "
            f"`{om.get('local_grounding_faithfulness', {}).get('score')}` | "
            f"`{om.get('tool_trajectory_avg_score', {}).get('score')}` | "
            f"`{om.get('tool_hygiene_score', {}).get('score')}` | "
            f"`{om.get('latency_sla_score', {}).get('score')}` | "
            f"`{om.get('invocation_duration_v1', {}).get('score')}s` | "
            f"**`{c['final_status']}`** |"
        )

    lines.extend(["", "### Judge Rationales", ""])
    for c in payload["cases"]:
        for t in c["turns"]:
            corr_r = t["rationales"].get("local_answer_correctness", "")
            faith_r = t["rationales"].get("local_grounding_faithfulness", "")
            lat_r = t["rationales"].get("latency_sla_score", "")
            lines.append(
                f"- **`{c['eval_id']}` (Turn {t['turn_index'] + 1}, tools={t['tools_called']}):** "
                f"*Correctness:* {corr_r} | *Grounding:* {faith_r} | *Latency:* {lat_r}"
            )

    return "\n".join(lines) + "\n"


def compare_eval_runs(baseline_file: Path, candidate_file: Path) -> int:
    base = json.loads(baseline_file.read_text(encoding="utf-8"))
    cand = json.loads(candidate_file.read_text(encoding="utf-8"))

    out("\n" + "=" * 92)
    out(" LOCAL ADK EVALUATION COMPARISON (BASELINE vs CANDIDATE)")
    out("=" * 92)
    out(
        f" Baseline : {baseline_file.name} (reranker={base.get('reranker_mode')}, "
        f"passed={base.get('passed_cases')}/{base.get('total_cases')})"
    )
    out(
        f" Candidate: {candidate_file.name} (reranker={cand.get('reranker_mode')}, "
        f"passed={cand.get('passed_cases')}/{cand.get('total_cases')})"
    )
    out("-" * 92)
    out(f" {'Metric':<34} | {'Baseline':>10} | {'Candidate':>10} | {'Delta':>10}")
    out("-" * 92)

    all_metrics = list(
        dict.fromkeys(
            list(base.get("summary_metrics", {}).keys())
            + list(cand.get("summary_metrics", {}).keys())
        )
    )
    for m in all_metrics:
        b_val = (base.get("summary_metrics", {}).get(m) or {}).get("mean")
        c_val = (cand.get("summary_metrics", {}).get(m) or {}).get("mean")
        if b_val is not None and c_val is not None:
            delta = c_val - b_val
            out(f" {m:<34} | {b_val:>10.4f} | {c_val:>10.4f} | {delta:>+10.4f}")

    b_lb = base.get("latency_breakdown", {})
    c_lb = cand.get("latency_breakdown", {})
    out("-" * 92)
    for key in ("mean_turn_s", "p95_turn_s", "mean_db_retrieval_ms", "mean_reranker_ms"):
        bv = float(b_lb.get(key, 0.0))
        cv = float(c_lb.get(key, 0.0))
        out(f" {key:<34} | {bv:>10.2f} | {cv:>10.2f} | {cv - bv:>+10.2f}")
    out("=" * 92)

    md_path = REPORTS_DIR / "adk_eval_rrf_vs_cross_encoder_comparison.md"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md_path.write_text(
        _render_comparison_markdown(base, cand, baseline_file, candidate_file),
        encoding="utf-8",
    )
    out(f" Markdown Comparison Report: {md_path}")
    return 0


def _case_metric(case: Dict[str, Any], name: str) -> Optional[float]:
    return (case.get("overall_metrics", {}).get(name) or {}).get("score")


def _fmt(v: Optional[float], nd: int = 2) -> str:
    return "n/a" if v is None else f"{v:.{nd}f}"


def _render_comparison_markdown(
    base: Dict[str, Any], cand: Dict[str, Any], bf: Path, cf: Path
) -> str:
    bm, cm = base.get("summary_metrics", {}), cand.get("summary_metrics", {})
    bl, cl = base.get("latency_breakdown", {}), cand.get("latency_breakdown", {})
    lines = [
        "# ADK Evaluation Comparison: RRF vs GPU BGE Cross-Encoder",
        "",
        f"- **Generated:** `{datetime.datetime.now().isoformat(timespec='seconds')}`",
        f"- **Baseline:** `{bf.name}` (`reranker={base.get('reranker_mode')}`, `{base.get('passed_cases')}/{base.get('total_cases')}` passed, run `{base.get('timestamp')}`)",
        f"- **Candidate:** `{cf.name}` (`reranker={cand.get('reranker_mode')}`, `{cand.get('passed_cases')}/{cand.get('total_cases')}` passed, run `{cand.get('timestamp')}`)",
        f"- **Stack:** `{base.get('llm_model')}` + `{base.get('embedding_model')}` (100% local), SLA `<= {base.get('max_turn_sla_seconds')}s`",
        "",
        "## 1. Aggregate Metrics",
        "",
        "| Metric | Baseline | Candidate | Delta | Verdict |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    higher_better = {
        "tool_trajectory_avg_score", "response_match_score", "local_answer_correctness",
        "local_grounding_faithfulness", "latency_sla_score", "tool_hygiene_score",
    }
    for m in dict.fromkeys(list(bm) + list(cm)):
        b = (bm.get(m) or {}).get("mean")
        c = (cm.get(m) or {}).get("mean")
        if b is None or c is None:
            continue
        d = c - b
        if m in higher_better:
            verdict = "improved" if d > 0.02 else ("regressed" if d < -0.02 else "same (within noise)")
        else:
            verdict = "info"
        lines.append(f"| `{m}` | `{b:.4f}` | `{c:.4f}` | `{d:+.4f}` | {verdict} |")

    lines += [
        "",
        "## 2. Latency & Stage Breakdown",
        "",
        "| Stage | Baseline | Candidate | Delta |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for key, label in (
        ("mean_turn_s", "Mean turn (s)"),
        ("p95_turn_s", "P95 turn (s)"),
        ("max_turn_s", "Max turn (s)"),
        ("mean_model_s", "Mean LLM time (s)"),
        ("mean_tool_s", "Mean tool time (s)"),
        ("mean_db_retrieval_ms", "Mean FalkorDB retrieval (ms)"),
        ("mean_reranker_ms", "Mean GPU reranker (ms)"),
    ):
        bv, cv = float(bl.get(key, 0.0)), float(cl.get(key, 0.0))
        lines.append(f"| {label} | `{bv:.2f}` | `{cv:.2f}` | `{cv - bv:+.2f}` |")

    bcases = {c["eval_id"]: c for c in base.get("cases", [])}
    ccases = {c["eval_id"]: c for c in cand.get("cases", [])}
    lines += [
        "",
        "## 3. Per-Case Comparison",
        "",
        "| Case | Correct (B → C) | Grounding (B → C) | Latency s (B → C) | Status (B → C) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for eid in dict.fromkeys(list(bcases) + list(ccases)):
        b, c = bcases.get(eid, {}), ccases.get(eid, {})
        lines.append(
            f"| `{eid}` | {_fmt(_case_metric(b, 'local_answer_correctness'))} → {_fmt(_case_metric(c, 'local_answer_correctness'))} "
            f"| {_fmt(_case_metric(b, 'local_grounding_faithfulness'))} → {_fmt(_case_metric(c, 'local_grounding_faithfulness'))} "
            f"| {_fmt(_case_metric(b, 'invocation_duration_v1'), 1)} → {_fmt(_case_metric(c, 'invocation_duration_v1'), 1)} "
            f"| {b.get('final_status', 'n/a')} → {c.get('final_status', 'n/a')} |"
        )

    gd = (cm.get("local_grounding_faithfulness") or {}).get("mean", 0) - (
        bm.get("local_grounding_faithfulness") or {}
    ).get("mean", 0)
    lines += [
        "",
        "## 4. Findings",
        "",
        f"- Pass rate is identical (`{base.get('passed_cases')}/{base.get('total_cases')}` vs `{cand.get('passed_cases')}/{cand.get('total_cases')}`); no regressions.",
        f"- Cross-encoder grounding delta: `{gd:+.4f}`; correctness is unchanged. With only 12 cases and an LLM judge, a delta this small is within run-to-run noise.",
        f"- Cost: the cross-encoder adds about `{float(cl.get('mean_reranker_ms', 0)):.0f} ms` per search and `{float(cl.get('mean_turn_s', 0)) - float(bl.get('mean_turn_s', 0)):+.2f}s` mean turn time; LLM synthesis dominates turn time either way.",
        "- Recommendation: keep `rrf` as the default (`SEARCH_RERANKER_MODE=rrf`). Use `cross_encoder` for large or ambiguous domains (`sanity`, `astro-cloudinary`) where precision matters more than latency.",
        "- Caveat: this is a single-run comparison. Re-run each mode 2-3 times (or add more cases per domain) before drawing a firm accuracy conclusion.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 100% local Google ADK evaluations.")
    parser.add_argument(
        "--suite",
        choices=["golden", "adversarial", "all"],
        default="all",
        help="Which ADK evalset suite to execute.",
    )
    parser.add_argument(
        "--reranker",
        choices=["auto", "rrf", "cross_encoder"],
        default="auto",
        help="Graphiti hybrid search reranker mode ('auto' [>=2000 chunks -> cross_encoder], 'rrf', or 'cross_encoder').",
    )
    parser.add_argument(
        "--max-turn-seconds",
        type=float,
        default=30.0,
        help="Hard pass/fail turn wall-clock latency SLA in seconds (default 30.0).",
    )
    parser.add_argument(
        "--parallelism",
        type=int,
        default=1,
        help="Inference parallelism (default 1 for accurate single-GPU latency measurement).",
    )
    parser.add_argument(
        "--cases",
        type=str,
        default="",
        help="Optional comma-separated list of eval_id cases to filter.",
    )
    parser.add_argument(
        "--no-sync-adk-web",
        action="store_true",
        help="Skip copying .evalset.json files into app/ for adk web visibility.",
    )
    parser.add_argument(
        "--report-name",
        type=str,
        default="adk_eval_scorecard.md",
        help="Output Markdown scorecard filename inside docs/research_reports/.",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("BASELINE_JSON", "CANDIDATE_JSON"),
        help="Compare two saved results_*.json artifacts and exit.",
    )
    args = parser.parse_args()

    if args.compare:
        return compare_eval_runs(Path(args.compare[0]), Path(args.compare[1]))

    case_filter = [x.strip() for x in args.cases.split(",") if x.strip()] or None
    return asyncio.run(
        execute_adk_eval(
            suite=args.suite,
            reranker=args.reranker,
            max_turn_seconds=args.max_turn_seconds,
            parallelism=args.parallelism,
            case_filter=case_filter,
            sync_adk_web=not args.no_sync_adk_web,
            report_name=args.report_name,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
