"""Phase 1/2(V3) + V4 Phase 2 Runtime 회귀 테스트.

agent.runtime.run_agent_query()가 실제 Streamlit이 사용하는 공개 진입점이므로,
이 함수를 직접 호출해 대표 케이스(정상 VALUE_LOOKUP / Invalid Point / CAUSE_EXPLAIN /
RAG 복합 질문)가 기대한 경로(routing_source, status)뿐 아니라 Phase 2(V3)에서 추가된
Trace 필드(request_id, analysis_calls, retrieval, measurements, timings)도 채워지는지 확인한다.

V4 Phase 2(Actual Tool Calling)부터 정상 경로(Structured Router 성공)는 dispatch()를
직접 부르지 않고 LLM이 선택한 Tool을 실행한다. 그래서 analysis_calls는 Tool Calling이
성공하면 비어 있는 게 정상이고(설계 원칙: analysis_calls와 tool_calls는 섞지 않음),
대신 tool_calls가 채워진다. Rule Fallback 경로(test_invalid_point_triggers_rule_fallback)는
Tool Calling을 시도하지 않으므로 기존 V3 동작(analysis_calls만 채움)을 그대로 유지한다.

기존 30문항 Ground Truth(tests/evaluation_questions.json)와 Router 평가 코드
(tests/test_router.py)는 건드리지 않는다. 여기서 쓰는 질문 문구는 그 평가셋의
vl_01/ce_01/mx_01과 동일한 질문을 재사용하되, 판정 기준은 run_agent_query()가
반환하는 AgentResponse 필드(intent/routing_source/status/trace 필드)에 대한
별도 검증이다.

실행:
    source venv/bin/activate
    pytest tests/test_agent_runtime.py -s
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.runtime import run_agent_query  # noqa: E402


def test_value_lookup_success():
    """정상 VALUE_LOOKUP 질문은 Structured Router로 처리되고 성공 응답을 반환해야 한다.

    Phase 2(V3) 추가 검증: request_id가 발급되고, measurements의 수치가 analysis_result의
    실측값과 일치해야 한다 (Numeric Consistency - 계획서 16절).

    V4 Phase 2: 정상 경로는 Actual Tool Calling이므로 get_wafer_measurement Tool이
    실제로 호출됐는지(tool_calls)를 확인한다. dispatch() 기반 analysis_calls는 Tool
    Calling이 성공한 경우 비어 있는 게 설계대로다(섞지 않음 원칙).
    """
    response = run_agent_query("7월 9일 Point 3의 실제 Etch Depth는 얼마야?")

    assert response.status == "SUCCESS"
    assert response.intent == "VALUE_LOOKUP"
    assert response.routing_source == "structured_router"
    assert response.entities.get("date") == "2024_07_09"
    assert response.entities.get("point_id") == "Point 03"
    assert not response.answer.strip().startswith("[")

    assert response.request_id
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].tool_name == "get_wafer_measurement"
    assert response.tool_calls[0].allowed is True
    assert response.tool_calls[0].success is True
    assert response.analysis_calls == []
    assert response.retrieval is not None and response.retrieval.status == "NOT_NEEDED"

    actual_value = response.analysis_result["actual_value"]["value"]
    assert response.measurements["etch_depth"]["value"] == actual_value

    assert set(response.timings) == {"structured_path_ms", "retrieval_ms", "generation_ms", "total_ms"}
    assert response.timings["retrieval_ms"] is None
    assert response.timings["structured_path_ms"] > 0
    assert response.timings["generation_ms"] > 0
    assert response.timings["total_ms"] >= response.timings["structured_path_ms"] + response.timings["generation_ms"]


def test_invalid_point_triggers_rule_fallback():
    """존재하지 않는 Point는 Structured Router Validation에서 걸러져 Rule Fallback으로
    넘어가고, 분석 결과는 에러로 처리돼야 한다 (계획서 S03 Invalid Point에 대응).
    다른 존재하는 Point 값으로 임의 대체되지 않았는지도 함께 확인한다.

    Phase 2 추가 검증: status가 문자열 휴리스틱이 아니라 INVALID_INPUT으로 구조화되고,
    error_type이 Rule Fallback 재시도가 만든 엉뚱한 사유("날짜 누락")가 아니라
    Structured Router Validation이 실제로 걸러낸 사유(INVALID_POINT)를 가리켜야
    한다. analysis_calls에도 실패 기록이 남아야 한다.
    """
    response = run_agent_query("Point 99 식각 깊이 알려줘")

    assert response.routing_source == "rule_fallback"
    assert response.fallback_reason is not None
    assert response.status == "INVALID_INPUT"
    assert response.error_type == "INVALID_POINT"
    known_other_point = response.entities.get("point_id") not in (None, "Point 99")
    assert not known_other_point, "존재하지 않는 Point가 다른 임의 Point로 대체됨"

    assert len(response.analysis_calls) == 1
    assert response.analysis_calls[0].success is False
    assert response.analysis_calls[0].status == "INVALID_INPUT"


def test_cause_explain_returns_structured_analysis():
    """CAUSE_EXPLAIN 질문은 구조화 분석 결과(SHAP/Sensitivity 포함)를 채워 반환해야 한다.

    V4 Phase 2: analyze_etch_change Tool이 내부적으로 기존 analyze_point_change를
    그대로 호출하므로(재구현 없음), analysis_result 구조는 V3와 동일하게 채워진다.
    """
    response = run_agent_query("7월 9일 Point 3이 왜 올랐어?")

    assert response.intent == "CAUSE_EXPLAIN"
    assert response.status == "SUCCESS"
    assert response.analysis_result  # Tool이 analyze_point_change 결과를 그대로 채움
    assert not response.answer.strip().startswith("[")

    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].tool_name == "analyze_etch_change"
    assert response.tool_calls[0].success is True
    assert response.analysis_calls == []
    assert response.retrieval is not None and response.retrieval.status == "NOT_NEEDED"


def test_mixed_question_returns_structured_and_rag_sources():
    """구조화 분석 + RAG 근거가 모두 필요한 MIXED 질문은 analysis_result와 sources가
    둘 다 채워져야 한다.

    Phase 2(V3) 추가 검증: retrieval.status가 SUCCESS로 채워지고, retrieval.sources와
    AgentResponse.sources가 같은 검색 결과를 가리켜야 한다.

    V4 Phase 2: MIXED는 analyze_etch_change + RAG Tool 두 종류를 LLM이 한 번에
    선택해야 한다(allowed_tools에 둘 다 포함돼 있으므로 둘 중 필요한 것을 고르게
    하는 설계 - agent/tool_policy.py 참고). Phase 9 Experiment C부터 RAG Tool은
    search_technical_documents/search_troubleshooting_cases 2종이 아니라
    search_rag_documents 1종으로 통합됐다.
    """
    response = run_agent_query(
        "7월 9일 Point 3이 증가한 현상과 관련된 과거 Troubleshooting 사례까지 같이 분석해줘."
    )

    assert response.intent == "MIXED"
    assert response.routing_source == "structured_router"
    assert response.analysis_result
    assert response.sources, "MIXED 질문인데 RAG 근거 문서가 비어 있음"

    assert response.retrieval is not None
    assert response.retrieval.status == "SUCCESS"
    assert response.retrieval.sources == response.sources
    assert response.retrieval.latency_ms is not None and response.retrieval.latency_ms > 0

    tool_names = {tc.tool_name for tc in response.tool_calls}
    assert "analyze_etch_change" in tool_names
    assert "search_rag_documents" in tool_names
    assert response.analysis_calls == []


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-s"]))
