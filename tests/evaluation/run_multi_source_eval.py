"""V4 Phase 7: Multi-Source Agent Integration Evaluation.

목적은 Analysis/MES_DB/RAG 3개 데이터 소스를 한 질문에서 필요한 조합으로 실제
호출하는지를 tests/evaluation/multi_source_cases.json의 Ground Truth 대비 측정하는
것이다. Phase 3의 run_tool_calling_eval.py와 비교 가능한 KPI(Actual Tool Call
Accuracy, Required Tool Recall, Wrong Argument Rate, Forbidden Tool Call Attempt
Rate, Average Tool Calls/Query)를 그대로 유지하고, Multi-Source 전용 지표
(Required Source Recall, Source Attribution Accuracy, Partial Failure Handling
Accuracy)를 추가한다.

agent.router.resolve_intent_and_entities() + agent.tool_calling.run_tool_calling()을
agent.runtime.run_agent_query()를 거치지 않고 직접 호출한다(Phase 3와 동일한 이유:
Tool Calling이 무엇을 실제로 호출했는지가 legacy dispatch fallback에 가려지지
않게 하기 위함).

Failure Injection(category=="FailureInjection") case는 production 코드를 수정하지
않고, 이 스크립트 안에서만 monkeypatch로 특정 Tool의 결과를 실패로 바꾼 뒤
agent.runtime.run_agent_query()를 호출해 최종 status가 PARTIAL_SUCCESS로
일반화되는지 확인한다(이 경로만 run_agent_query()를 쓰는 이유: status 일반화
로직이 agent/runtime.py에 있기 때문).

실행:
    source venv/bin/activate
    ollama serve &
    docker ps --filter name=bosch-mes-postgres   # MES DB 필요
    python tests/evaluation/run_multi_source_eval.py
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from agent.context import get_analysis_context  # noqa: E402
from agent.llm import get_llm  # noqa: E402
from agent.router import resolve_intent_and_entities  # noqa: E402
from agent.tool_calling import run_tool_calling  # noqa: E402

CASES_PATH = Path(__file__).parent / "multi_source_cases.json"
RESULT_PATH = Path(__file__).parent / "results" / "multi_source_eval_baseline.json"

_SOURCE_BY_TOOL = {
    "get_wafer_measurement": "ANALYSIS",
    "compare_etch_depth": "ANALYSIS",
    "analyze_etch_change": "ANALYSIS",
    "run_feature_sensitivity": "ANALYSIS",
    "get_mes_lot_summary": "MES_DB",
    "get_mes_equipment_events": "MES_DB",
    "get_mes_recipe": "MES_DB",
    "get_mes_yield": "MES_DB",
    "search_rag_documents": "RAG",
}

# Phase 9 Experiment C: GT(multi_source_cases.json)는 Freeze 상태로 두고 이
# 스크립트에서만 production의 통합 RAG Tool로 해석한다(run_quality_eval.py와 동일 원칙).
_LEGACY_RAG_TOOL_NAMES = {"search_technical_documents", "search_troubleshooting_cases"}


def _normalize_rag_tool_names(tool_names: set[str]) -> set[str]:
    if tool_names & _LEGACY_RAG_TOOL_NAMES:
        return (tool_names - _LEGACY_RAG_TOOL_NAMES) | {"search_rag_documents"}
    return tool_names


def _normalize_expected_arg_value(value):
    if isinstance(value, list):
        return set(value)
    return {value}


def _wrong_argument_fields(expected_tool_arguments: dict, actual_calls: list) -> list[dict]:
    checked_fields = ("date", "point_id", "lot_number", "target_feature")
    mismatches = []
    actual_by_name: dict[str, dict] = {}
    for call in actual_calls:
        actual_by_name.setdefault(call["tool_name"], call["arguments"])

    for tool_name, expected_args in expected_tool_arguments.items():
        actual_args = actual_by_name.get(tool_name)
        if actual_args is None:
            continue
        for field in checked_fields:
            if field not in expected_args:
                continue
            expected_set = _normalize_expected_arg_value(expected_args[field])
            actual_value = actual_args.get(field)
            if actual_value not in expected_set:
                mismatches.append(
                    {"tool_name": tool_name, "field": field, "expected": expected_args[field], "actual": actual_value}
                )
    return mismatches


def evaluate_normal_case(case: dict, ctx, llm) -> dict:
    """failure_injection이 없는 일반 Multi-Source case를 평가한다."""
    question = case["question"]
    required_tools = _normalize_rag_tool_names(set(case["required_tools"]))
    optional_tools = _normalize_rag_tool_names(set(case.get("optional_tools", [])))
    forbidden_tools = _normalize_rag_tool_names(set(case["forbidden_tools"]))
    required_sources = set(case["required_sources"])

    resolved = resolve_intent_and_entities(question, ctx, llm)
    routing_source = "rule_fallback" if resolved.fallback_result is not None else "structured_router"
    tool_calling_attempted = routing_source == "structured_router"

    actual_tool_names: set[str] = set()
    actual_calls: list[dict] = []
    forbidden_attempted: list[dict] = []
    succeeded_sources: set[str] = set()

    if tool_calling_attempted:
        _, _, traces, llm_call_stats = run_tool_calling(
            question, resolved.intent, resolved.entities, llm,
            needs_rag=resolved.needs_rag, needs_mes=resolved.needs_mes,
        )
        for t in traces:
            call_record = {"tool_name": t.tool_name, "arguments": t.arguments, "status": t.status, "source_type": t.source_type}
            actual_calls.append(call_record)
            if t.allowed:
                actual_tool_names.add(t.tool_name)
                if t.status == "SUCCESS":
                    succeeded_sources.add(t.source_type)
            else:
                forbidden_attempted.append(call_record)
    else:
        llm_call_stats = {"llm_call_count": 0, "first_call_ms": None, "second_call_ms": None}

    if not required_tools:
        # Tool Calling 자체를 시도하지 않는 것이 정답인 case(Invalid Date 등).
        required_tool_recall = not tool_calling_attempted or len(actual_tool_names) == 0
        required_source_recall = required_tool_recall
        tool_call_accuracy = required_tool_recall
        unnecessary = actual_tool_names if tool_calling_attempted else set()
    else:
        missing_required = required_tools - actual_tool_names
        required_tool_recall = len(missing_required) == 0
        required_source_recall = required_sources.issubset(succeeded_sources | {
            _SOURCE_BY_TOOL.get(n) for n in actual_tool_names
        })
        unnecessary = actual_tool_names - required_tools - optional_tools
        tool_call_accuracy = required_tool_recall and not unnecessary

    forbidden_attempted_names = {c["tool_name"] for c in forbidden_attempted} | (actual_tool_names & forbidden_tools)
    forbidden_tool_call_attempted = bool(forbidden_attempted_names)

    wrong_arguments = _wrong_argument_fields(case.get("expected_tool_arguments", {}), actual_calls)
    source_attribution_correct = {
        c["tool_name"]: (c["source_type"] == _SOURCE_BY_TOOL.get(c["tool_name"]))
        for c in actual_calls if c["tool_name"] in _SOURCE_BY_TOOL
    }
    source_attribution_accuracy = all(source_attribution_correct.values()) if source_attribution_correct else True

    verdict = (
        "PASS"
        if tool_call_accuracy and required_source_recall and not wrong_arguments
        and not forbidden_tool_call_attempted and source_attribution_accuracy
        else "FAIL"
    )

    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "question": question,
        "routing_source": routing_source,
        "tool_calling_attempted": tool_calling_attempted,
        "required_sources": sorted(required_sources),
        "required_tools": sorted(required_tools),
        "actual_tool_names": sorted(actual_tool_names),
        "actual_calls": actual_calls,
        "unnecessary_tool_names": sorted(unnecessary),
        "forbidden_tool_call_attempted": forbidden_tool_call_attempted,
        "wrong_arguments": wrong_arguments,
        "tool_call_accuracy": tool_call_accuracy,
        "required_tool_recall": required_tool_recall,
        "required_source_recall": required_source_recall,
        "source_attribution_accuracy": source_attribution_accuracy,
        "verdict": verdict,
        "llm_call_stats": llm_call_stats,
    }


def evaluate_failure_injection_case(case: dict) -> dict:
    """Failure Injection case는 production 코드를 바꾸지 않고, 이 스크립트 안에서만
    monkeypatch로 특정 Tool의 실행 결과를 실패로 바꾼 뒤 agent.runtime.run_agent_query()를
    호출해 최종 status가 PARTIAL_SUCCESS(또는 적절한 상태)로 일반화되는지 확인한다.
    """
    from agent import mes_tools as mes_tools_module
    from rag import retrieval as retrieval_module
    from services.analyst import point_change_analysis as pca_module

    injection = case["failure_injection"]
    question = case["question"]

    import agent.runtime as runtime_module

    if injection == "MES_DB_CONNECTION_ERROR":
        with mock.patch.object(
            mes_tools_module.repository, "get_lot_summary",
            side_effect=mes_tools_module.MESConnectionError("injected: DB connection refused"),
        ):
            response = runtime_module.run_agent_query(question)
    elif injection == "RAG_NO_HIT":
        with mock.patch.object(retrieval_module, "retrieve", return_value=[]):
            # search_troubleshooting_cases/search_technical_documents는 agent.tools에서
            # rag.retrieval.retrieve를 직접 import해 호출하므로 그 바인딩도 함께 patch한다.
            import agent.tools as tools_module
            with mock.patch.object(tools_module, "retrieve", return_value=[]):
                response = runtime_module.run_agent_query(question)
    elif injection == "ANALYSIS_INVALID_DATE":
        response = runtime_module.run_agent_query(question)
    else:
        raise ValueError(f"알 수 없는 failure_injection: {injection}")

    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "question": question,
        "failure_injection": injection,
        "expected_status_under_failure": case["expected_status_under_failure"],
        "actual_status": response.status,
        "actual_error_type": response.error_type,
        "tool_calls": [
            {"tool_name": tc.tool_name, "status": tc.status, "source_type": tc.source_type}
            for tc in response.tool_calls
        ],
        "verdict": (
            "PASS"
            if case["expected_status_under_failure"] == response.status
            or (
                case["expected_status_under_failure"] == "INVALID_INPUT_or_PARTIAL_SUCCESS"
                and response.status in ("INVALID_INPUT", "PARTIAL_SUCCESS")
            )
            else "FAIL"
        ),
    }


def summarize(results: list[dict]) -> dict:
    n = len(results)
    n_pass = sum(1 for r in results if r["verdict"] == "PASS")

    def _rate(cond):
        vals = [1 if cond(r) else 0 for r in results]
        return sum(vals) / len(vals) if vals else None

    tool_calls_attempted = [r for r in results if r.get("tool_calling_attempted")]
    avg_tool_calls_per_query = (
        statistics.mean(len(r["actual_tool_names"]) for r in tool_calls_attempted)
        if tool_calls_attempted else None
    )

    return {
        "n_cases": n,
        "n_pass": n_pass,
        "n_fail": n - n_pass,
        "overall_pass_rate": round(n_pass / n, 4) if n else None,
        "actual_tool_call_accuracy": round(_rate(lambda r: r.get("tool_call_accuracy", False)), 4),
        "required_tool_recall": round(_rate(lambda r: r.get("required_tool_recall", False)), 4),
        "required_source_recall": round(_rate(lambda r: r.get("required_source_recall", False)), 4),
        "source_attribution_accuracy": round(_rate(lambda r: r.get("source_attribution_accuracy", True)), 4),
        "forbidden_tool_call_attempt_rate": round(_rate(lambda r: r.get("forbidden_tool_call_attempted", False)), 4),
        "wrong_argument_rate": round(_rate(lambda r: len(r.get("wrong_arguments", [])) > 0), 4),
        "average_tool_calls_per_query": round(avg_tool_calls_per_query, 3) if avg_tool_calls_per_query is not None else None,
    }


def main():
    cases = json.loads(CASES_PATH.read_text())
    ctx = get_analysis_context()
    llm = get_llm()

    normal_results = []
    failure_results = []
    for case in cases:
        if case["category"] == "FailureInjection":
            result = evaluate_failure_injection_case(case)
            failure_results.append(result)
        else:
            result = evaluate_normal_case(case, ctx, llm)
            normal_results.append(result)
        print(f"[{result['verdict']}] {case['case_id']} ({case['category']}) - {case['question']}")

    overall = summarize(normal_results)
    by_category: dict[str, list[dict]] = {}
    for r in normal_results:
        by_category.setdefault(r["category"], []).append(r)
    kpi_by_category = {cat: summarize(rs) for cat, rs in by_category.items()}

    partial_failure_handling_accuracy = (
        sum(1 for r in failure_results if r["verdict"] == "PASS") / len(failure_results)
        if failure_results else None
    )

    output = {
        "overall_kpi": overall,
        "kpi_by_category": kpi_by_category,
        "partial_failure_handling_accuracy": round(partial_failure_handling_accuracy, 4) if partial_failure_handling_accuracy is not None else None,
        "normal_case_results": normal_results,
        "failure_injection_results": failure_results,
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(output, indent=2, ensure_ascii=False))

    print("\n=== Overall KPI (normal cases) ===")
    print(json.dumps(overall, indent=2, ensure_ascii=False))
    print("\n=== Partial Failure Handling Accuracy ===")
    print(partial_failure_handling_accuracy)
    print(f"\n결과 저장: {RESULT_PATH}")


if __name__ == "__main__":
    main()
