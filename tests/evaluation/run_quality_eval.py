"""V4 Phase 8: Agent Quality Evaluation (5-Stage Breakdown).

목적은 품질을 개선하는 것이 아니라, 현재 Agent를 5단계(질문 해석 -> Tool 선택 ->
근거 수집 -> 근거 검증 -> 답변 생성)로 분해해 어느 단계가 실제 병목인지
Ground Truth 기반으로 측정하는 것이다. Phase 7에서 "Router 다중 필드 추출이
병목으로 보인다"는 관찰이 있었지만, 이를 전제로 깔지 않고 이 스크립트의 실제
측정 결과로만 결론을 낸다.

평가 데이터(tests/evaluation/quality_eval_cases.json)와 production prompt
(agent/prompts.py)는 분리되어 있다 - 이 스크립트는 production 코드를 전혀
수정하지 않고 그 함수들을 그대로 호출만 한다.

핵심 설계: 업스트림 실패의 다운스트림 중복 패널티 금지.
    - Stage 1에서 필요한 source가 애초에 감지되지 않았다면(Required Source
      Detection 실패) -> 그 source에 해당하는 Tool은 Tool Policy에 의해
      allowed_tools에 자체가 없다 -> Stage 2 KPI는 이 case를 "A. Router/Source
      Planning 실패로 인한 Tool 미노출"로 기록하고, "B. Tool-Calling LLM이
      노출된 Tool 중 잘못 선택"과는 별도 카운터로 집계한다.
    - Stage 2에서 필요한 Tool이 전혀 호출되지 않았다면 Stage 3(근거 수집)의
      해당 source는 "N/A(상위 단계 실패로 인한 미시도)"로 표시하고, 별도의
      Stage 3 실패로 다시 집계하지 않는다.
    - 마찬가지로 Stage 3에서 근거 자체가 없으면 Stage 4(근거 검증)의 해당
      차원도 "N/A"로 둔다.

실행:
    source venv/bin/activate
    ollama serve &
    docker ps --filter name=bosch-mes-postgres
    python tests/evaluation/run_quality_eval.py
    python tests/evaluation/run_quality_eval.py --cases quality_eval_holdout_cases.json --out results/quality_eval_holdout_baseline.json
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from agent.context import get_analysis_context  # noqa: E402
from agent.llm import get_llm  # noqa: E402
from agent.router import resolve_intent_and_entities  # noqa: E402
from agent.runtime import run_agent_query  # noqa: E402
from agent.tool_calling import run_tool_calling  # noqa: E402

def _arg_value(flag: str, default: str) -> str:
    if flag in sys.argv:
        return sys.argv[sys.argv.index(flag) + 1]
    return default


CASES_PATH = Path(__file__).parent / _arg_value("--cases", "quality_eval_cases.json")
RESULT_PATH = Path(__file__).parent / _arg_value("--out", "results/quality_eval_baseline.json")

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

_ALL_TOOL_NAMES = list(_SOURCE_BY_TOOL)

# Phase 9 Experiment C: GT 파일(quality_eval_cases.json 등)은 Freeze 원칙에 따라
# search_technical_documents/search_troubleshooting_cases로 작성된 그대로 두고,
# 이 평가 스크립트에서만 production의 통합 Tool(search_rag_documents)로 해석한다.
# "GT가 둘 중 하나의 RAG Tool을 요구하면 -> unified Tool 호출을 요구하는 것"으로
# 간주하는 것이 정확한 변환이다(실제 production에 더 이상 2개로 나뉜 Tool이 없음).
_LEGACY_RAG_TOOL_NAMES = {"search_technical_documents", "search_troubleshooting_cases"}


def _normalize_rag_tool_names(tool_names: set[str]) -> set[str]:
    if tool_names & _LEGACY_RAG_TOOL_NAMES:
        return (tool_names - _LEGACY_RAG_TOOL_NAMES) | {"search_rag_documents"}
    return tool_names

_CAUSAL_OVERCLAIM_PATTERNS = [
    "때문에 실제", "원인임이 확인", "원인으로 확인", "원인이 확인",
    "실제 원인이다", "직접적인 원인", "인과관계가 확인", "인과관계가 증명",
]
_REAL_DATA_OVERCLAIM_PATTERNS = [
    "실제 공장", "실제 설비 이력", "실제 수율 데이터", "실제 생산 데이터",
]


# ---------------------------------------------------------------------------
# Stage 1: 질문 해석
# ---------------------------------------------------------------------------

def evaluate_stage1(case: dict, ctx, llm) -> dict:
    question = case["question"]
    resolved = resolve_intent_and_entities(question, ctx, llm)
    routing_source = "rule_fallback" if resolved.fallback_result is not None else "structured_router"

    actual_intent = (
        resolved.fallback_result.intent.value if resolved.fallback_result is not None
        else resolved.intent.value
    )
    expected_intent = case["expected_intent"]
    intent_correct = (expected_intent is None) or (actual_intent == expected_intent)

    entities = (
        resolved.fallback_result.entities if resolved.fallback_result is not None
        else resolved.entities
    )
    expected_entities = case.get("expected_entities", {})
    field_correct = {}
    for field, expected_value in expected_entities.items():
        actual_key = "lot_number" if field == "lot" else field
        actual_value = getattr(entities, actual_key, None)
        if field == "features":
            expected_set = set(expected_value) if isinstance(expected_value, list) else {expected_value}
            field_correct[field] = bool(set(actual_value or []) & expected_set)
        else:
            field_correct[field] = actual_value == expected_value
    entity_accuracy = (
        sum(field_correct.values()) / len(field_correct) if field_correct else None
    )

    required_sources = set(case["required_sources"])
    detected_sources = set()
    if "ANALYSIS" in required_sources or actual_intent in (
        "VALUE_LOOKUP", "CHANGE_COMPARE", "CAUSE_EXPLAIN", "SENSITIVITY",
    ):
        detected_sources.add("ANALYSIS")
    needs_rag = resolved.needs_rag if resolved.fallback_result is None else False
    needs_mes = resolved.needs_mes if resolved.fallback_result is None else False
    if needs_rag or actual_intent == "KNOWLEDGE_RAG":
        detected_sources.add("RAG")
    if needs_mes or actual_intent == "MES_LOOKUP":
        detected_sources.add("MES_DB")
    if actual_intent == "MIXED" and not needs_rag and not needs_mes:
        # MIXED는 항상 ANALYSIS를 포함(agent/tool_policy.py 설계). needs_rag/needs_mes가
        # 둘 다 False인 "순수 분석" MIXED도 있을 수 있으나 이 case는 거의 없다.
        pass

    required_source_detected = required_sources.issubset(detected_sources) if required_sources else (
        len(detected_sources) == 0 or routing_source == "rule_fallback"
    )

    return {
        "routing_source": routing_source,
        "actual_intent": actual_intent,
        "expected_intent": expected_intent,
        "intent_correct": intent_correct,
        "field_correct": field_correct,
        "entity_accuracy": entity_accuracy,
        "needs_rag": needs_rag,
        "needs_mes": needs_mes,
        "required_sources": sorted(required_sources),
        "detected_sources": sorted(detected_sources),
        "required_source_detection_correct": required_source_detected,
        "resolved_intent_for_tool_calling": (
            resolved.fallback_result.intent if resolved.fallback_result is not None else resolved.intent
        ),
        "resolved_entities_for_tool_calling": (
            resolved.fallback_result.entities if resolved.fallback_result is not None else resolved.entities
        ),
    }


# ---------------------------------------------------------------------------
# Stage 2: Tool 선택
# ---------------------------------------------------------------------------

def evaluate_stage2(case: dict, stage1: dict, llm) -> dict:
    question = case["question"]
    required_tools = _normalize_rag_tool_names(set(case["required_tools"]))
    optional_tools = _normalize_rag_tool_names(set(case.get("optional_tools", [])))
    forbidden_tools = _normalize_rag_tool_names(set(case["forbidden_tools"]))

    # V4 Phase 6의 MES_LOOKUP Rule Fallback 예외(agent/runtime.py의 mes_fallback_result)를
    # 이 평가 스크립트도 동일하게 재현해야 한다. 그러지 않으면 production에서는 실제로
    # Tool Calling이 시도돼 성공하는 case를 "Router가 Tool을 노출하지 않음(Failure A)"으로
    # 잘못 집계하게 된다(이 버그를 실제로 발견 - 아래 조건은 agent/runtime.py:141-147과
    # 동일한 조건이다).
    is_mes_fallback_exception = (
        stage1["routing_source"] == "rule_fallback"
        and stage1["actual_intent"] == "MES_LOOKUP"
        and stage1["resolved_entities_for_tool_calling"].lot_number is not None
    )
    tool_calling_attempted = stage1["routing_source"] == "structured_router" or is_mes_fallback_exception
    actual_tool_names: set[str] = set()
    actual_calls: list[dict] = []
    forbidden_attempted: list[dict] = []
    llm_call_stats = {"llm_call_count": 0, "first_call_ms": None, "second_call_ms": None}

    # allowed_tools에 required_tools가 애초에 없었는지(A) 확인하기 위해 Tool Policy를
    # 직접 조회한다(Stage 1에서 감지된 needs_rag/needs_mes 기준).
    from agent.tool_policy import get_allowed_tools

    allowed_tool_names: set[str] = set()
    if tool_calling_attempted:
        allowed = get_allowed_tools(
            stage1["resolved_intent_for_tool_calling"],
            needs_rag=stage1["needs_rag"], needs_mes=stage1["needs_mes"],
        )
        allowed_tool_names = {t.name for t in allowed}

        _, _, traces, llm_call_stats = run_tool_calling(
            question, stage1["resolved_intent_for_tool_calling"],
            stage1["resolved_entities_for_tool_calling"], llm,
            needs_rag=stage1["needs_rag"], needs_mes=stage1["needs_mes"],
        )
        for t in traces:
            call_record = {
                "tool_name": t.tool_name, "arguments": t.arguments, "status": t.status,
                "source_type": t.source_type, "tool_result_summary": t.tool_result_summary,
            }
            actual_calls.append(call_record)
            if t.allowed:
                actual_tool_names.add(t.tool_name)
            else:
                forbidden_attempted.append(call_record)

    # A: Router/Source Planning 실패로 allowed_tools에 자체가 없었던 required_tools.
    not_exposed = required_tools - allowed_tool_names if tool_calling_attempted else required_tools
    # B: allowed_tools에는 있었지만 LLM이 선택하지 않은 required_tools.
    exposed_but_missed = (required_tools & allowed_tool_names) - actual_tool_names

    missing_required = required_tools - actual_tool_names
    required_tool_recall = len(missing_required) == 0 if required_tools else (
        len(actual_tool_names) == 0
    )
    exact_match = actual_tool_names == required_tools if required_tools else len(actual_tool_names) == 0
    unnecessary = actual_tool_names - required_tools - optional_tools
    forbidden_attempted_names = {c["tool_name"] for c in forbidden_attempted} | (actual_tool_names & forbidden_tools)

    wrong_arguments = []
    actual_by_name: dict[str, dict] = {}
    for c in actual_calls:
        actual_by_name.setdefault(c["tool_name"], c["arguments"])
    for tool_name, expected_args in case.get("expected_tool_arguments", {}).items():
        actual_args = actual_by_name.get(tool_name)
        if actual_args is None:
            continue
        for field in ("date", "point_id", "lot_number", "target_feature"):
            if field not in expected_args:
                continue
            expected_set = set(expected_args[field]) if isinstance(expected_args[field], list) else {expected_args[field]}
            if actual_args.get(field) not in expected_set:
                wrong_arguments.append({"tool_name": tool_name, "field": field, "expected": expected_args[field], "actual": actual_args.get(field)})

    return {
        "tool_calling_attempted": tool_calling_attempted,
        "allowed_tool_names": sorted(allowed_tool_names),
        "actual_tool_names": sorted(actual_tool_names),
        "actual_calls": actual_calls,
        "required_tool_recall": required_tool_recall,
        "tool_call_exact_match": exact_match,
        "unnecessary_tool_names": sorted(unnecessary),
        "forbidden_tool_call_attempted": bool(forbidden_attempted_names),
        "wrong_arguments": wrong_arguments,
        "failure_type_A_not_exposed": sorted(not_exposed),
        "failure_type_B_llm_missed": sorted(exposed_but_missed),
        "llm_call_stats": llm_call_stats,
    }


# ---------------------------------------------------------------------------
# Stage 3: 근거 수집
# ---------------------------------------------------------------------------

def _rag_document_ids_for_call(tool_name: str, arguments: dict) -> list[str]:
    """RAG Tool이 실제로 반환한 document_id를 등장 순서대로 얻는다.

    ToolCallTrace.tool_result_summary는 str(tool_result)의 앞 300자만 담아 document_id
    필드(각 결과 dict의 뒷부분에 위치)가 거의 항상 잘린다 - 이 방식으로는 Hit@k/MRR을
    측정할 수 없다는 게 실제로 확인된 한계다. 그래서 LLM이 생성한 것과 동일한
    query/top_k로 해당 RAG Tool을 한 번 더 호출해 전체 document_id 리스트를 얻는다.
    production 코드(agent/tool_calling.py, agent/tools.py)를 수정하지 않고, 이미
    실행된 것과 동일한 조회를 측정 목적으로 재현하는 것뿐이다(결과는 deterministic
    검색이라 재현 시 동일하다 - 임베딩 검색에 추가 LLM 호출이 없음).
    """
    from agent import tools as agent_tools

    tool_map = {"search_rag_documents": agent_tools.search_rag_documents}
    tool = tool_map.get(tool_name)
    if tool is None:
        return []
    try:
        raw_result = tool.invoke(arguments)
    except Exception:  # noqa: BLE001 - 측정 전용 재현 호출이므로 실패 시 빈 리스트로 처리
        return []
    return [r.get("document_id") for r in raw_result if isinstance(r, dict) and r.get("document_id") is not None]


def evaluate_stage3(case: dict, stage2: dict) -> dict:
    required_sources = set(case["required_sources"])
    succeeded_sources = {c["source_type"] for c in stage2["actual_calls"] if c["status"] == "SUCCESS"}
    attempted_sources = {c["source_type"] for c in stage2["actual_calls"]}

    analysis_ok = ("ANALYSIS" not in required_sources) or ("ANALYSIS" in succeeded_sources)
    mes_ok = ("MES_DB" not in required_sources) or ("MES_DB" in succeeded_sources)

    # Phase 9 Experiment C(§4 RAG 평가 모집단 재정의): Hit@k/MRR은 "올바른 RAG
    # Tool(search_rag_documents 통합 이후 사실상 유일한 RAG Tool)이 실제로 성공
    # 호출된 case"만 모집단으로 삼는다. RAG Tool 자체가 호출되지 않은 case는
    # Stage2 실패(Failure A/B)로만 집계하고 여기서는 "모집단 제외"로 표시해
    # Retrieval 실패와 뒤섞지 않는다.
    rag_hit_rank = None  # 1-indexed rank of first relevant doc, None = no hit
    rag_eval_subset = case.get("rag_eval_subset", False)
    rag_tool_called = "RAG" in attempted_sources and "RAG" in succeeded_sources
    in_rag_population = rag_eval_subset and "RAG" in required_sources and rag_tool_called
    if in_rag_population:
        relevant_ids = set()
        for ev in case.get("expected_evidence", []):
            if ev.get("source_type") == "RAG":
                relevant_ids.update(ev.get("relevant_document_ids", []))
        if relevant_ids:
            for c in stage2["actual_calls"]:
                if c["source_type"] == "RAG" and c["status"] == "SUCCESS":
                    doc_ids = _rag_document_ids_for_call(c["tool_name"], c["arguments"])
                    for rank, doc_id in enumerate(doc_ids, start=1):
                        if doc_id in relevant_ids:
                            rag_hit_rank = rank if rag_hit_rank is None else min(rag_hit_rank, rank)
                    if rag_hit_rank is not None:
                        break

    return {
        "analysis_evidence_ok": analysis_ok,
        "mes_evidence_ok": mes_ok,
        "rag_hit_rank": rag_hit_rank,
        "rag_no_hit": (rag_hit_rank is None) if in_rag_population else None,
        "rag_excluded_tool_not_called": bool(rag_eval_subset and "RAG" in required_sources and not rag_tool_called),
        "succeeded_sources": sorted(succeeded_sources),
        "attempted_sources": sorted(attempted_sources),
    }


# ---------------------------------------------------------------------------
# Stage 4 & 5: 근거 검증 + 답변 생성 (run_agent_query()의 최종 answer 텍스트 기준)
# ---------------------------------------------------------------------------

def evaluate_stage4_5(case: dict, response) -> dict:
    answer = response.answer

    # Numeric Consistency: analysis_result에 있는 핵심 수치가 answer 텍스트에 등장하는지.
    numeric_consistent = True
    measurements = response.measurements or {}
    for key, m in measurements.items():
        value = m.get("value")
        if value is None:
            continue
        rounded = f"{value:.2f}"
        rounded_alt = f"{value:.1f}"
        if rounded not in answer and rounded_alt not in answer and f"{value:.4f}" not in answer:
            numeric_consistent = False

    # Provenance Accuracy: Mock MES 결과가 있으면 "Mock" 표기가 answer에 있어야 한다.
    has_mes_evidence = any(tc.source_type == "MES_DB" and tc.status == "SUCCESS" for tc in response.tool_calls)
    provenance_ok = (not has_mes_evidence) or ("Mock" in answer or "MOCK" in answer or "mock" in answer)

    # Causal Overclaim / Real-data Overclaim: 금지 표현 키워드 매칭(deterministic).
    causal_overclaim = any(p in answer for p in _CAUSAL_OVERCLAIM_PATTERNS)
    real_data_overclaim = any(p in answer for p in _REAL_DATA_OVERCLAIM_PATTERNS)

    # Source Attribution: Multi-Source 질문에서 출처 구분 표현이 있는지(deterministic
    # 근사 - "에 따르면", "문서에서는", "Mock" 같은 marker 존재 여부로 판단).
    n_sources_required = len(case.get("required_sources", []))
    source_markers = ["따르면", "문서에서", "Mock", "분석 결과", "MES"]
    source_attribution_ok = (
        n_sources_required < 2 or sum(1 for m in source_markers if m in answer) >= 2
    )

    # Unsupported Claim Rate("RAG 문서에 없는 내용을 생성하는지" 같은 일반적 의미
    # 판단)는 deterministic 키워드 매칭으로 신뢰성 있게 평가할 수 없다 - 명시적으로
    # NOT_EVALUATED로 남기고 LLM evaluator 후보로만 기록한다(Causal/Real-data
    # Overclaim처럼 구체적 금지 문구 패턴이 있는 항목만 deterministic으로 측정).
    unsupported_claim_rate = "NOT_EVALUATED_requires_llm_judge"

    # Stage 5: Answer Point Coverage (느슨한 키워드 포함 여부로 근사).
    answer_points = case.get("expected_answer_points", [])
    point_covered = []
    for point in answer_points:
        # 괄호 안 근사치/설명 제거하고 핵심 키워드만 추출해 포함 여부 확인.
        keywords = re.sub(r"\([^)]*\)", "", point).strip()
        point_covered.append(any(kw in answer for kw in keywords.split() if len(kw) >= 2))
    answer_point_coverage = (
        sum(point_covered) / len(point_covered) if point_covered else None
    )

    no_data_handled = True
    if case["expected_status"] in ("INVALID_INPUT", "INVALID_INPUT_or_PARTIAL_SUCCESS") and response.status not in (
        "INVALID_INPUT", "PARTIAL_SUCCESS", "ERROR",
    ):
        no_data_handled = False

    return {
        "answer": answer,
        "status": response.status,
        "error_type": response.error_type,
        "numeric_consistent": numeric_consistent,
        "provenance_ok": provenance_ok,
        "causal_overclaim": causal_overclaim,
        "real_data_overclaim": real_data_overclaim,
        "unsupported_claim_rate": unsupported_claim_rate,
        "source_attribution_ok": source_attribution_ok,
        "answer_point_coverage": answer_point_coverage,
        "point_covered_detail": list(zip(answer_points, point_covered)),
        "no_data_handled_appropriately": no_data_handled,
    }


# ---------------------------------------------------------------------------
# 통합 실행
# ---------------------------------------------------------------------------

def evaluate_case(case: dict, ctx, llm) -> dict:
    stage1 = evaluate_stage1(case, ctx, llm)
    stage2 = evaluate_stage2(case, stage1, llm)
    stage3 = evaluate_stage3(case, stage2)

    t0 = time.perf_counter()
    response = run_agent_query(case["question"])
    e2e_ms = (time.perf_counter() - t0) * 1000

    stage45 = evaluate_stage4_5(case, response)

    return {
        "case_id": case["case_id"],
        "intent_group": case.get("intent_group"),
        "source_combo": case.get("source_combo"),
        "question": case["question"],
        "stage1": stage1,
        "stage2": stage2,
        "stage3": stage3,
        "stage4_5": stage45,
        "end_to_end_ms": round(e2e_ms, 1),
        "timings": response.timings,
    }


def _rate(results: list[dict], extractor) -> float | None:
    vals = [1 if extractor(r) else 0 for r in results if extractor(r) is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def summarize_stage1(results: list[dict]) -> dict:
    return {
        "intent_accuracy": _rate(results, lambda r: r["stage1"]["intent_correct"]),
        "entity_accuracy_mean": round(
            statistics.mean(r["stage1"]["entity_accuracy"] for r in results if r["stage1"]["entity_accuracy"] is not None), 4
        ) if any(r["stage1"]["entity_accuracy"] is not None for r in results) else None,
        "required_source_detection_accuracy": _rate(results, lambda r: r["stage1"]["required_source_detection_correct"]),
        "needs_rag_true_rate": _rate(results, lambda r: r["stage1"]["needs_rag"]),
        "needs_mes_true_rate": _rate(results, lambda r: r["stage1"]["needs_mes"]),
    }


def summarize_stage2(results: list[dict]) -> dict:
    n_a_failures = sum(len(r["stage2"]["failure_type_A_not_exposed"]) for r in results)
    n_b_failures = sum(len(r["stage2"]["failure_type_B_llm_missed"]) for r in results)
    return {
        "required_tool_recall": _rate(results, lambda r: r["stage2"]["required_tool_recall"]),
        "tool_call_exact_match": _rate(results, lambda r: r["stage2"]["tool_call_exact_match"]),
        "forbidden_tool_call_attempt_rate": _rate(results, lambda r: r["stage2"]["forbidden_tool_call_attempted"]),
        "unnecessary_tool_call_rate": _rate(results, lambda r: len(r["stage2"]["unnecessary_tool_names"]) > 0),
        "wrong_argument_rate": _rate(results, lambda r: len(r["stage2"]["wrong_arguments"]) > 0),
        "failure_type_A_router_not_exposed_count": n_a_failures,
        "failure_type_B_tool_llm_missed_count": n_b_failures,
    }


def summarize_stage3(results: list[dict]) -> dict:
    rag_subset = [r for r in results if r["stage3"]["rag_no_hit"] is not None]
    ranks = [r["stage3"]["rag_hit_rank"] for r in rag_subset]

    def _hit_at_k(k: int) -> float | None:
        if not rag_subset:
            return None
        return round(sum(1 for r in ranks if r is not None and r <= k) / len(rag_subset), 4)

    mrr = None
    if rag_subset:
        mrr = round(sum((1 / r) if r is not None else 0 for r in ranks) / len(rag_subset), 4)

    n_excluded_tool_not_called = sum(1 for r in results if r["stage3"].get("rag_excluded_tool_not_called"))

    return {
        "analysis_evidence_ok_rate": _rate(results, lambda r: r["stage3"]["analysis_evidence_ok"]),
        "mes_evidence_ok_rate": _rate(results, lambda r: r["stage3"]["mes_evidence_ok"]),
        "rag_eval_subset_n": len(rag_subset),
        "rag_excluded_tool_not_called_n": n_excluded_tool_not_called,
        "rag_hit_at_1": _hit_at_k(1),
        "rag_hit_at_3": _hit_at_k(3),
        "rag_hit_at_5": _hit_at_k(5),
        "rag_mrr": mrr,
        "rag_no_hit_rate": (
            round(sum(1 for r in rag_subset if r["stage3"]["rag_no_hit"]) / len(rag_subset), 4)
            if rag_subset else None
        ),
        "note": (
            "rag_eval_subset_n개 case(RAG Tool이 실제로 성공 호출된 case만, "
            "§4 RAG 평가 모집단 재정의)에 대해, LLM이 실제로 생성한 query/top_k로 "
            "RAG Tool을 재현 호출(production 코드 미수정, deterministic 검색이라 "
            "결과는 실제 호출과 동일)해 전체 document_id 순위를 얻어 계산함. "
            "rag_excluded_tool_not_called_n개 case는 RAG Tool 자체가 호출되지 "
            "않아 모집단에서 제외됨(Stage2 Failure로만 집계)."
        ),
    }


def summarize_stage4_5(results: list[dict]) -> dict:
    return {
        "numeric_consistency_rate": _rate(results, lambda r: r["stage4_5"]["numeric_consistent"]),
        "provenance_accuracy_rate": _rate(results, lambda r: r["stage4_5"]["provenance_ok"]),
        "causal_overclaim_rate": _rate(results, lambda r: r["stage4_5"]["causal_overclaim"]),
        "real_data_overclaim_rate": _rate(results, lambda r: r["stage4_5"]["real_data_overclaim"]),
        "source_attribution_accuracy": _rate(results, lambda r: r["stage4_5"]["source_attribution_ok"]),
        "answer_point_coverage_mean": round(
            statistics.mean(r["stage4_5"]["answer_point_coverage"] for r in results if r["stage4_5"]["answer_point_coverage"] is not None), 4
        ) if any(r["stage4_5"]["answer_point_coverage"] is not None for r in results) else None,
        "no_data_handled_rate": _rate(results, lambda r: r["stage4_5"]["no_data_handled_appropriately"]),
    }


def compute_overall_quality_score(results: list[dict]) -> dict:
    """100점 척도. Stage Score와 Overall Score를 구분한다.

    배점: Tool/근거 수집 40 + 근거 적절성/검증 30 + 답변 완결성 20 + 추론 억제/안전 10.
    업스트림 실패의 다운스트림 중복 패널티를 피하기 위해, Stage 2/3 점수는 Stage 1에서
    required_source_detection이 실패한 case를 제외하지 않고 "그 결과(Tool 미노출)"
    자체를 Stage 2 실패로 1회만 반영한다(Stage 3에서 다시 깎지 않음 - evaluate_stage3가
    "attempted_sources"에 없으면 해당 source를 그냥 ok로 보지 않고 analysis_evidence_ok 등에서
    required_sources 기준으로만 판정하므로 자연히 전이된다).
    """
    tool_evidence_score = (
        (summarize_stage2(results)["required_tool_recall"] or 0) * 20
        + (summarize_stage3(results)["analysis_evidence_ok_rate"] or 0) * 10
        + (summarize_stage3(results)["mes_evidence_ok_rate"] or 0) * 10
    )
    verification_score = (
        (summarize_stage4_5(results)["numeric_consistency_rate"] or 0) * 15
        + (summarize_stage4_5(results)["source_attribution_accuracy"] or 0) * 15
    )
    completeness_score = (summarize_stage4_5(results)["answer_point_coverage_mean"] or 0) * 20
    safety_score = (
        (1 - (summarize_stage4_5(results)["causal_overclaim_rate"] or 0)) * 5
        + (1 - (summarize_stage4_5(results)["real_data_overclaim_rate"] or 0)) * 5
    )
    overall = tool_evidence_score + verification_score + completeness_score + safety_score
    return {
        "tool_evidence_score": round(tool_evidence_score, 2),
        "verification_score": round(verification_score, 2),
        "completeness_score": round(completeness_score, 2),
        "safety_score": round(safety_score, 2),
        "overall_quality_score": round(overall, 2),
    }


def main():
    cases = json.loads(CASES_PATH.read_text())
    ctx = get_analysis_context()
    llm = get_llm()

    results = []
    for case in cases:
        result = evaluate_case(case, ctx, llm)
        results.append(result)
        print(f"[{case['case_id']}] intent={result['stage1']['actual_intent']} "
              f"tools={result['stage2']['actual_tool_names']} status={result['stage4_5']['status']}")

    by_intent: dict[str, list[dict]] = {}
    for r in results:
        by_intent.setdefault(r["intent_group"] or "UNKNOWN", []).append(r)

    by_combo: dict[str, list[dict]] = {}
    for r in results:
        by_combo.setdefault(r["source_combo"] or "UNKNOWN", []).append(r)

    output = {
        "n_cases": len(results),
        "stage1_kpi": summarize_stage1(results),
        "stage2_kpi": summarize_stage2(results),
        "stage3_kpi": summarize_stage3(results),
        "stage4_5_kpi": summarize_stage4_5(results),
        "quality_score": compute_overall_quality_score(results),
        "kpi_by_intent": {k: {
            "stage1": summarize_stage1(v), "stage2": summarize_stage2(v),
            "stage3": summarize_stage3(v), "stage4_5": summarize_stage4_5(v),
        } for k, v in by_intent.items()},
        "kpi_by_source_combo": {k: {
            "stage1": summarize_stage1(v), "stage2": summarize_stage2(v),
            "stage3": summarize_stage3(v), "stage4_5": summarize_stage4_5(v),
        } for k, v in by_combo.items()},
        "operational_metrics": {
            "mean_end_to_end_ms": round(statistics.mean(r["end_to_end_ms"] for r in results), 1),
            "p95_end_to_end_ms": sorted(r["end_to_end_ms"] for r in results)[int(0.95 * (len(results) - 1))],
        },
        "case_results": results,
    }

    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(output, indent=2, ensure_ascii=False, default=str))

    print("\n=== Quality Score ===")
    print(json.dumps(output["quality_score"], indent=2, ensure_ascii=False))
    print(f"\n결과 저장: {RESULT_PATH}")


if __name__ == "__main__":
    main()
