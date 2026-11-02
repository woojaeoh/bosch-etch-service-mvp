from __future__ import annotations

from agent.context import get_analysis_context
from agent.llm import get_llm
from agent.router import route_question_structured
from agent.schemas import AgentResponse
from services.analyst.intent_router import Intent
from rag.assistant import generate_response
from rag.retrieval import retrieve


def run_agent_query(question: str) -> AgentResponse:
    """실제 사용자 질문 처리의 공개 진입점.

    Streamlit과 Evaluation이 모두 이 함수를 통해 동일한 경로
    (Structured Router -> Validation -> Rule Fallback -> dispatch -> RAG -> Ollama)를 거치도록
    통합한다 (V3 계획서 Phase 1). 분석 로직(services/analyst/*)과 Structured Router 자체
    (agent/router.py)는 수정하지 않고 그대로 호출만 감싼다.

    에러 상태 판단은 기존 함수가 이미 반환하는 신호(AnalysisResult.error,
    generate_response()가 "[...]" 형식으로 반환하는 에러 문자열)만 그대로 옮긴다.
    Trace 확장과 에러 유형 세분화는 Phase 2에서 다룬다.
    """
    ctx = get_analysis_context()
    llm = get_llm()

    result, trace = route_question_structured(question, ctx, llm)

    rag_chunks: list[dict] = []
    if result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED):
        rag_chunks = retrieve(question)

    answer = generate_response(question, result, rag_chunks=rag_chunks)

    is_error = bool(result.error) or answer.startswith("[")
    return AgentResponse(
        question=question,
        answer=answer,
        intent=result.intent.value if result.intent else None,
        entities=_entities_to_dict(result.entities),
        routing_source="structured_router" if trace.used_structured_router else "rule_fallback",
        fallback_reason=trace.fallback_reason,
        analysis_result=result.data,
        sources=rag_chunks,
        status="error" if is_error else "success",
        error_type=("ANALYSIS_ERROR" if result.error else "LLM_CONNECTION_FAILURE") if is_error else None,
    )


def _entities_to_dict(entities) -> dict:
    if entities is None:
        return {}
    return {
        "date": entities.date,
        "lot_number": entities.lot_number,
        "wafer_number": entities.wafer_number,
        "point_id": entities.point_id,
        "features": entities.features,
    }
