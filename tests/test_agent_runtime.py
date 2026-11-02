"""Phase 1 Runtime 회귀 테스트.

agent.runtime.run_agent_query()가 실제 Streamlit이 사용하는 공개 진입점이므로,
이 함수를 직접 호출해 대표 케이스(정상 VALUE_LOOKUP / Invalid Point / CAUSE_EXPLAIN /
RAG 복합 질문)가 기대한 경로(routing_source, status)로 처리되는지 확인한다.

기존 30문항 Ground Truth(tests/evaluation_questions.json)와 Router 평가 코드
(tests/test_router.py)는 건드리지 않는다. 여기서 쓰는 질문 문구는 그 평가셋의
vl_01/ce_01/mx_01과 동일한 질문을 재사용하되, 판정 기준은 run_agent_query()가
반환하는 AgentResponse 필드(intent/routing_source/status)에 대한 별도 검증이다.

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
    """정상 VALUE_LOOKUP 질문은 Structured Router로 처리되고 성공 응답을 반환해야 한다."""
    response = run_agent_query("7월 9일 Point 3의 실제 Etch Depth는 얼마야?")

    assert response.status == "success"
    assert response.intent == "VALUE_LOOKUP"
    assert response.routing_source == "structured_router"
    assert response.entities.get("date") == "2024_07_09"
    assert response.entities.get("point_id") == "Point 03"
    assert not response.answer.strip().startswith("[")


def test_invalid_point_triggers_rule_fallback():
    """존재하지 않는 Point는 Structured Router Validation에서 걸러져 Rule Fallback으로
    넘어가고, 분석 결과는 에러로 처리돼야 한다 (계획서 S03 Invalid Point에 대응).
    다른 존재하는 Point 값으로 임의 대체되지 않았는지도 함께 확인한다.
    """
    response = run_agent_query("Point 99 식각 깊이 알려줘")

    assert response.routing_source == "rule_fallback"
    assert response.fallback_reason is not None
    assert response.status == "error"
    known_other_point = response.entities.get("point_id") not in (None, "Point 99")
    assert not known_other_point, "존재하지 않는 Point가 다른 임의 Point로 대체됨"


def test_cause_explain_returns_structured_analysis():
    """CAUSE_EXPLAIN 질문은 구조화 분석 결과(SHAP/Sensitivity 포함)를 채워 반환해야 한다."""
    response = run_agent_query("7월 9일 Point 3이 왜 올랐어?")

    assert response.intent == "CAUSE_EXPLAIN"
    assert response.status == "success"
    assert response.analysis_result  # dispatch()가 analyze_point_change 결과를 채움
    assert not response.answer.strip().startswith("[")


def test_mixed_question_returns_structured_and_rag_sources():
    """구조화 분석 + RAG 근거가 모두 필요한 MIXED 질문은 analysis_result와 sources가
    둘 다 채워져야 한다."""
    response = run_agent_query(
        "7월 9일 Point 3이 증가한 현상과 관련된 과거 Troubleshooting 사례까지 같이 분석해줘."
    )

    assert response.intent == "MIXED"
    assert response.routing_source == "structured_router"
    assert response.analysis_result
    assert response.sources, "MIXED 질문인데 RAG 근거 문서가 비어 있음"


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-s"]))
