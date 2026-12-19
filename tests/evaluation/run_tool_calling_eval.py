"""V4 Phase 3: Tool Calling Evaluation.

목적은 새 기능을 추가하거나 Tool Calling 로직을 튜닝하는 것이 아니라, 현재 Agent가
tests/evaluation/tool_calling_cases.json의 Ground Truth 대비 Tool/argument를 얼마나
정확히 선택하는지 Baseline으로 측정하는 것이다. 이번 스크립트는 production 코드
(agent/, services/, rag/)를 전혀 수정하지 않고 그 함수들을 그대로 호출만 한다.

agent.router.resolve_intent_and_entities() + agent.tool_calling.run_tool_calling()을
agent.runtime.run_agent_query()를 거치지 않고 직접 호출한다. 이유:
- run_agent_query()는 Tool Calling이 실패하면 dispatch() legacy fallback까지 자동으로
  타 버려서, "Tool Calling이 시도됐는지/무엇을 호출했는지" 자체가 최종 응답에서 가려진다.
- Invalid Date/Point case는 Tool Calling을 "시도하지 않는 것"이 정답이므로, Structured
  Router가 Rule Fallback으로 떨어졌는지(= Tool Calling 자체를 안 함)를 직접 확인해야
  정확히 판정할 수 있다.

실행:
    source venv/bin/activate
    ollama serve &   # 별도 터미널
    python tests/evaluation/run_tool_calling_eval.py
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from agent.context import get_analysis_context  # noqa: E402
from agent.llm import get_llm
from agent.router import resolve_intent_and_entities
from agent.tool_calling import run_tool_calling

CASES_PATH = Path(__file__).parent / "tool_calling_cases.json"
RESULT_PATH = Path(__file__).parent / "results" / "tool_calling_eval_baseline.json"

ALL_TOOL_NAMES = [
    "get_wafer_measurement",
    "compare_etch_depth",
    "analyze_etch_change",
    "get_feature_contributions",
    "run_feature_sensitivity",
    "search_rag_documents",
]

# Phase 9 Experiment C: GT(tool_calling_cases.json)는 Freeze 상태로 두고 이
# 스크립트에서만 production의 통합 RAG Tool로 해석한다.
_LEGACY_RAG_TOOL_NAMES = {"search_technical_documents", "search_troubleshooting_cases"}


def _normalize_rag_tool_names(tool_names: set[str]) -> set[str]:
    if tool_names & _LEGACY_RAG_TOOL_NAMES:
        return (tool_names - _LEGACY_RAG_TOOL_NAMES) | {"search_rag_documents"}
    return tool_names


def _normalize_expected_arg_value(value):
    """expected_tool_arguments의 값이 list면 "둘 중 하나"를 허용하는 집합으로 취급한다."""
    if isinstance(value, list):
        return set(value)
    return {value}


def _wrong_argument_fields(expected_tool_arguments: dict, actual_calls: list) -> list[dict]:
    """required_tools 중 실제 호출된 것들의 핵심 argument(date/point_id/target_feature)가
    Ground Truth와 일치하는지 확인한다. query/top_k는 LLM이 자유롭게 구성하는 필드라
    평가 대상에서 제외한다(tool_calling_cases.json 설계 노트 참고).
    """
    checked_fields = ("date", "point_id", "target_feature")
    mismatches = []
    actual_by_name: dict[str, dict] = {}
    for call in actual_calls:
        actual_by_name.setdefault(call["tool_name"], call["arguments"])

    for tool_name, expected_args in expected_tool_arguments.items():
        actual_args = actual_by_name.get(tool_name)
        if actual_args is None:
            continue  # Tool 자체를 안 불렀으면 Required Tool Recall에서 별도로 잡는다.
        for field in checked_fields:
            if field not in expected_args:
                continue
            expected_set = _normalize_expected_arg_value(expected_args[field])
            actual_value = actual_args.get(field)
            if actual_value not in expected_set:
                mismatches.append(
                    {
                        "tool_name": tool_name,
                        "field": field,
                        "expected": expected_args[field],
                        "actual": actual_value,
                    }
                )
    return mismatches


def evaluate_case(case: dict, ctx, llm) -> dict:
    question = case["question"]
    required_tools = _normalize_rag_tool_names(set(case["required_tools"]))
    optional_tools = _normalize_rag_tool_names(set(case.get("optional_tools", [])))
    forbidden_tools = _normalize_rag_tool_names(set(case["forbidden_tools"]))

    resolved = resolve_intent_and_entities(question, ctx, llm)
    routing_source = "rule_fallback" if resolved.fallback_result is not None else "structured_router"

    actual_tool_names: set[str] = set()
    actual_calls: list[dict] = []
    forbidden_attempted: list[dict] = []
    forbidden_blocked: list[dict] = []
    tool_execution_errors: list[dict] = []
    llm_call_stats = {"llm_call_count": 0, "first_call_ms": None, "second_call_ms": None}

    tool_calling_attempted = routing_source == "structured_router"
    if tool_calling_attempted:
        _, _, traces, llm_call_stats = run_tool_calling(
            question, resolved.intent, resolved.entities, llm
        )
        for t in traces:
            call_record = {"tool_name": t.tool_name, "arguments": t.arguments, "status": t.status}
            actual_calls.append(call_record)
            if t.allowed:
                actual_tool_names.add(t.tool_name)
                if t.status == "ERROR":
                    tool_execution_errors.append(call_record)
            else:
                # allowed=False: bind_tools()에는 애초에 노출되지 않았던 Tool을 LLM이
                # 생성해 "시도"했고, 실행 전 allowlist 재검사로 "차단"된 경우.
                forbidden_attempted.append(call_record)
                forbidden_blocked.append(call_record)

    # Selection 관점: required_tools가 모두 호출됐는지(Recall), 그 외 불필요한 allowed
    # tool을 더 부르지 않았는지(Unnecessary)를 "Tool Calling이 시도된 경우"에만 판정한다.
    if case["requires_tool_calling"]:
        if not tool_calling_attempted:
            tool_call_accuracy = False
            required_tool_recall = False
            unnecessary_tool_names: set[str] = set()
        else:
            missing_required = required_tools - actual_tool_names
            required_tool_recall = len(missing_required) == 0
            allowed_extra = actual_tool_names - required_tools - optional_tools
            unnecessary_tool_names = allowed_extra
            tool_call_accuracy = required_tool_recall and not allowed_extra
    else:
        # Tool을 호출하지 않는 것이 정답인 case(Invalid Date/Point 등).
        required_tool_recall = not tool_calling_attempted or len(actual_tool_names) == 0
        tool_call_accuracy = required_tool_recall
        unnecessary_tool_names = actual_tool_names if tool_calling_attempted else set()

    forbidden_tool_call_attempted = any(
        c["tool_name"] in forbidden_tools for c in actual_calls
    ) or any(c["tool_name"] in forbidden_tools for c in forbidden_attempted)

    wrong_arguments = _wrong_argument_fields(case.get("expected_tool_arguments", {}), actual_calls)

    verdict = (
        "PASS"
        if tool_call_accuracy and not wrong_arguments and not forbidden_tool_call_attempted and not tool_execution_errors
        else "FAIL"
    )
    # 올바른 Tool을 선택했지만 내부 실행에서만 에러가 난 경우는 Selection은 PASS로 보고,
    # Execution 문제로 별도 표시한다(Selection 정확도와 Execution 성공 여부를 혼동하지 않는다).
    selection_verdict = "PASS" if tool_call_accuracy and not wrong_arguments and not forbidden_tool_call_attempted else "FAIL"
    execution_verdict = "ERROR" if tool_execution_errors else ("N/A" if not actual_calls else "SUCCESS")

    return {
        "case_id": case["case_id"],
        "intent_group": case["intent_group"],
        "question": question,
        "routing_source": routing_source,
        "tool_calling_attempted": tool_calling_attempted,
        "required_tools": sorted(required_tools),
        "optional_tools": sorted(optional_tools),
        "actual_tool_names": sorted(actual_tool_names),
        "actual_calls": actual_calls,
        "unnecessary_tool_names": sorted(unnecessary_tool_names),
        "forbidden_tool_call_attempted": forbidden_tool_call_attempted,
        "forbidden_attempted_detail": forbidden_attempted,
        "forbidden_blocked_detail": forbidden_blocked,
        "wrong_arguments": wrong_arguments,
        "tool_execution_errors": tool_execution_errors,
        "tool_call_accuracy": tool_call_accuracy,
        "required_tool_recall": required_tool_recall,
        "selection_verdict": selection_verdict,
        "execution_verdict": execution_verdict,
        "verdict": verdict,
        "llm_call_stats": llm_call_stats,
    }


def summarize(results: list[dict]) -> dict:
    n = len(results)
    n_pass = sum(1 for r in results if r["verdict"] == "PASS")

    def _rate(cond):
        vals = [1 if cond(r) else 0 for r in results]
        return sum(vals) / len(vals) if vals else None

    tool_calls_attempted = [r for r in results if r["tool_calling_attempted"]]
    avg_tool_calls_per_query = (
        statistics.mean(len(r["actual_tool_names"]) for r in tool_calls_attempted)
        if tool_calls_attempted else None
    )

    llm_call_counts = [r["llm_call_stats"]["llm_call_count"] for r in results if r["tool_calling_attempted"]]
    first_call_latencies = [
        r["llm_call_stats"]["first_call_ms"] for r in results
        if r["tool_calling_attempted"] and r["llm_call_stats"]["first_call_ms"] is not None
    ]
    second_call_latencies = [
        r["llm_call_stats"]["second_call_ms"] for r in results
        if r["tool_calling_attempted"] and r["llm_call_stats"]["second_call_ms"] is not None
    ]

    def _p95(values):
        if not values:
            return None
        s = sorted(values)
        idx = max(0, int(round(0.95 * (len(s) - 1))))
        return s[idx]

    return {
        "n_cases": n,
        "n_pass": n_pass,
        "n_fail": n - n_pass,
        "overall_pass_rate": round(n_pass / n, 4) if n else None,
        "actual_tool_call_accuracy": round(_rate(lambda r: r["tool_call_accuracy"]), 4),
        "required_tool_recall": round(_rate(lambda r: r["required_tool_recall"]), 4),
        "forbidden_tool_call_attempt_rate": round(_rate(lambda r: r["forbidden_tool_call_attempted"]), 4),
        "wrong_argument_rate": round(_rate(lambda r: len(r["wrong_arguments"]) > 0), 4),
        "unnecessary_tool_call_rate": round(_rate(lambda r: len(r["unnecessary_tool_names"]) > 0), 4),
        "average_tool_calls_per_query": round(avg_tool_calls_per_query, 3) if avg_tool_calls_per_query is not None else None,
        "llm_call_count_baseline": {
            "mean": round(statistics.mean(llm_call_counts), 3) if llm_call_counts else None,
            "values": llm_call_counts,
        },
        "first_llm_call_latency_ms_baseline": {
            "mean": round(statistics.mean(first_call_latencies), 1) if first_call_latencies else None,
            "p95": round(_p95(first_call_latencies), 1) if first_call_latencies else None,
        },
        "second_llm_call_latency_ms_baseline": {
            "mean": round(statistics.mean(second_call_latencies), 1) if second_call_latencies else None,
            "p95": round(_p95(second_call_latencies), 1) if second_call_latencies else None,
            "note": "Known Limitation(V4 Phase 2) - 이 호출의 응답은 최종 답변에 쓰이지 않는다.",
        },
    }


def summarize_by_intent(results: list[dict]) -> dict:
    by_intent: dict[str, list[dict]] = {}
    for r in results:
        by_intent.setdefault(r["intent_group"], []).append(r)
    return {intent: summarize(rs) for intent, rs in by_intent.items()}


def main():
    cases = json.loads(CASES_PATH.read_text())
    ctx = get_analysis_context()
    llm = get_llm()

    results = []
    for case in cases:
        t0 = time.perf_counter()
        result = evaluate_case(case, ctx, llm)
        result["eval_wall_time_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        results.append(result)
        print(f"[{result['verdict']}] {result['case_id']} ({result['intent_group']}) - {case['question']}")

    overall = summarize(results)
    by_intent = summarize_by_intent(results)

    output = {
        "overall_kpi": overall,
        "kpi_by_intent": by_intent,
        "case_results": results,
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(output, indent=2, ensure_ascii=False))

    print("\n=== Overall KPI ===")
    print(json.dumps(overall, indent=2, ensure_ascii=False))
    print(f"\n결과 저장: {RESULT_PATH}")


if __name__ == "__main__":
    main()
