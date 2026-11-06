from __future__ import annotations

import logging
import time
import uuid

from agent.context import get_analysis_context
from agent.llm import get_llm
from agent.router import route_question_structured
from agent.schemas import AgentResponse
from agent.tracing import AnalysisCallTrace, RetrievalTrace
from services.analyst.intent_router import Intent
from rag.assistant import generate_response
from rag.retrieval import retrieve

logger = logging.getLogger(__name__)

_SAFE_USER_FACING_ERROR_MESSAGE = (
    "[내부 오류] 질문을 처리하는 중 예기치 않은 문제가 발생했습니다. 다시 시도해 주세요."
)
_SAFE_TIMEOUT_MESSAGE = (
    "[분석 시간 초과] 분석이 제한 시간 내에 끝나지 않았습니다. 잠시 후 다시 시도해 주세요."
)

# rag/assistant.call_ollama()가 연결 실패/호출 오류를 예외 대신 이 두 접두사 문자열로
# 변환해 돌려준다(기존 함수 수정 금지 범위이므로 그대로 둠). Phase 1까지는
# answer.startswith("[")로만 뭉뚱그려 판단했는데, 이번 Phase에서 둘을 구분된
# error_type으로 분류해 "연결 자체가 안 된 것"과 "호출은 됐지만 실패한 것"을 구별한다.
_OLLAMA_CONNECTION_FAILURE_PREFIX = "[Ollama 연결 실패]"
_OLLAMA_CALL_ERROR_PREFIX = "[Ollama 호출 오류]"

# agent/router.py._validate_parsed_query()가 반환하는 fallback_reason 문자열의 접두사.
# Validation이 "왜" Rule Fallback으로 넘어갔는지를 구분해 INVALID_POINT/INVALID_DATE처럼
# 구체적인 입력 오류 유형으로 분류하기 위한 참조용 패턴이다(agent/router.py는 수정하지 않음).
_INVALID_DATE_FALLBACK_PREFIX = "존재하지 않는 날짜"
_INVALID_POINT_FALLBACK_PREFIX = "존재하지 않는 point_id"

_STRUCTURED_INTENTS = (
    Intent.VALUE_LOOKUP,
    Intent.CHANGE_COMPARE,
    Intent.CAUSE_EXPLAIN,
    Intent.SENSITIVITY,
    Intent.MIXED,
)

# Intent별로 dispatch()가 실제 호출하는 분석 함수 이름. dispatch() 자체를 수정하지 않고도
# Trace에 "무엇이 호출됐는지"를 남기기 위한 고정 매핑이다 (계획서 20절 Tool Policy의
# Intent -> Tool 매핑과 동일한 대응 관계). 실제 LangChain Tool Calling이 아니라
# dispatch() 기반 구조화 분석 경로를 가리키므로 AnalysisCallTrace로 기록한다
# (agent/tools.py의 @tool 함수를 실제로 호출하게 되면 별도 tool_calls 필드를 추가한다).
_INTENT_ANALYSIS_FUNCTION_NAME = {
    Intent.VALUE_LOOKUP: "get_actual_value",
    Intent.CHANGE_COMPARE: "compare_actual_values",
    Intent.CAUSE_EXPLAIN: "analyze_point_change",
    Intent.SENSITIVITY: "run_feature_sensitivity",
    Intent.MIXED: "analyze_point_change",
}


def run_agent_query(question: str) -> AgentResponse:
    """실제 사용자 질문 처리의 공개 진입점이자, 이 서비스의 공개 Runtime 경계다.

    Streamlit과 Evaluation이 모두 이 함수를 통해 동일한 경로
    (Structured Router -> Validation -> Rule Fallback -> dispatch -> RAG -> Ollama)를 거치도록
    통합한다 (V3 계획서 Phase 1). 분석 로직(services/analyst/*)과 Structured Router 자체
    (agent/router.py)는 수정하지 않고 그대로 호출만 감싼다.

    Phase 6: 이 경계 안에서 발생하는 어떤 예외도 밖으로 그대로 새지 않도록 최소한의
    구조화된 예외 처리를 추가한다 (Phase 4/5에서 TimeoutError/내부 예외가 그대로
    전파되는 것을 FAIL로 확인한 것에 대한 수정). TimeoutError는 status="TIMEOUT",
    error_type="ANALYSIS_TIMEOUT"으로, 그 외 예외는 status="ERROR"로 변환한다.
    사용자에게 보이는 answer에는 고정된 안전 문구만 넣고, 실제 예외 타입/메시지는
    logger.exception()으로 서버 로그에만 남긴다(Stack Trace/내부 경로/컬럼명이
    브라우저 화면까지 노출되지 않도록 분리).
    """
    request_id = str(uuid.uuid4())
    try:
        return _run_agent_query_inner(question, request_id)
    except TimeoutError:
        logger.exception("run_agent_query timeout (request_id=%s)", request_id)
        return AgentResponse(
            request_id=request_id,
            question=question,
            answer=_SAFE_TIMEOUT_MESSAGE,
            status="TIMEOUT",
            error_type="ANALYSIS_TIMEOUT",
        )
    except Exception:  # noqa: BLE001 - 이 함수는 서비스의 공개 경계이므로 어떤 예외도 밖으로 새면 안 됨
        logger.exception("run_agent_query unhandled exception (request_id=%s)", request_id)
        return AgentResponse(
            request_id=request_id,
            question=question,
            answer=_SAFE_USER_FACING_ERROR_MESSAGE,
            status="ERROR",
            error_type="INTERNAL_EXCEPTION",
        )


def _run_agent_query_inner(question: str, request_id: str) -> AgentResponse:
    """run_agent_query()의 실제 처리 로직. 예외 처리 경계는 run_agent_query()에만 둔다.

    Phase 2에서는 이 호출 과정 자체를 request_id로 묶어 추적 가능하게 만든다:
    - structured_path_ms: route_question_structured() 호출 전체(Structured Router LLM
      호출 + Validation + Rule Fallback + dispatch() 실행)에 걸린 시간. 이 네 단계가
      route_question_structured() 내부에서 하나로 묶여 있어 더 세분화하려면
      agent/router.py 내부 구조를 바꿔야 한다 - 이번 Phase 범위 밖이므로, 이름 자체에
      "이 구간이 무엇을 포함하는지"를 명시해 routing_ms로 오해되지 않게 한다.
    - retrieval_ms / generation_ms: RAG 검색, Ollama 응답 생성 각각의 소요 시간.
    - total_ms: 전체 소요 시간.
    """
    t_start = time.perf_counter()

    ctx = get_analysis_context()
    llm = get_llm()

    t_structured_path_start = time.perf_counter()
    result, trace = route_question_structured(question, ctx, llm)
    structured_path_ms = (time.perf_counter() - t_structured_path_start) * 1000

    analysis_calls = _build_analysis_call_trace(result)

    retrieval_trace: RetrievalTrace | None = None
    rag_chunks: list[dict] = []
    retrieval_ms: float | None = None
    if result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED):
        t_retrieval_start = time.perf_counter()
        rag_chunks = retrieve(question)
        retrieval_ms = (time.perf_counter() - t_retrieval_start) * 1000
        retrieval_trace = RetrievalTrace(
            status="SUCCESS" if rag_chunks else "EMPTY",
            query=question,
            sources=rag_chunks,
            latency_ms=retrieval_ms,
        )
    else:
        retrieval_trace = RetrievalTrace(status="NOT_NEEDED", query=question)

    t_generation_start = time.perf_counter()
    answer = generate_response(question, result, rag_chunks=rag_chunks)
    generation_ms = (time.perf_counter() - t_generation_start) * 1000

    status, error_type = _classify_outcome(result, trace, answer)
    measurements = _extract_measurements(result)

    total_ms = (time.perf_counter() - t_start) * 1000

    return AgentResponse(
        request_id=request_id,
        question=question,
        answer=answer,
        intent=result.intent.value if result.intent else None,
        entities=_entities_to_dict(result.entities),
        routing_source="structured_router" if trace.used_structured_router else "rule_fallback",
        fallback_reason=trace.fallback_reason,
        analysis_calls=analysis_calls,
        retrieval=retrieval_trace,
        analysis_result=result.data,
        sources=rag_chunks,
        measurements=measurements,
        status=status,
        error_type=error_type,
        timings={
            "structured_path_ms": round(structured_path_ms, 1),
            "retrieval_ms": round(retrieval_ms, 1) if retrieval_ms is not None else None,
            "generation_ms": round(generation_ms, 1),
            "total_ms": round(total_ms, 1),
        },
    )


def _build_analysis_call_trace(result) -> list[AnalysisCallTrace]:
    """dispatch()가 호출했을 분석 함수 1건을 Trace로 남긴다.

    dispatch() 내부를 수정해 실제 호출 시점에 계측하지 않고, 호출이 끝난 뒤의
    AnalysisResult(entities/data/error)만 보고 사후적으로 성공/실패를 분류한다.
    RAG 전용(KNOWLEDGE_RAG) 질문은 구조화 분석 함수를 호출하지 않으므로 빈 리스트를 반환한다.
    """
    if result.intent not in _STRUCTURED_INTENTS:
        return []

    function_name = _INTENT_ANALYSIS_FUNCTION_NAME.get(result.intent, result.intent.value)
    arguments = {
        "date": result.entities.date if result.entities else None,
        "point_id": result.entities.point_id if result.entities else None,
        "lot_number": result.entities.lot_number if result.entities else None,
        "wafer_number": result.entities.wafer_number if result.entities else None,
    }

    if result.error is not None:
        is_missing_entity = any(
            keyword in result.error for keyword in ("찾지 못했습니다", "정보가", "필요합니다")
        )
        return [
            AnalysisCallTrace(
                function_name=function_name,
                arguments=arguments,
                success=False,
                status="INVALID_INPUT" if is_missing_entity else "ERROR",
                error_type=result.error,
            )
        ]

    if not result.data:
        return [
            AnalysisCallTrace(
                function_name=function_name,
                arguments=arguments,
                success=False,
                status="EMPTY",
            )
        ]

    return [
        AnalysisCallTrace(
            function_name=function_name,
            arguments=arguments,
            success=True,
            status="SUCCESS",
        )
    ]


def _classify_outcome(result, trace, answer: str) -> tuple[str, str | None]:
    """RoutingTrace.fallback_reason, AnalysisResult.error, Ollama 응답 문자열을 보고
    구조화된 (status, error_type)을 만든다.

    계획서 13절의 표준 상태값(SUCCESS/EMPTY/INVALID_INPUT/TIMEOUT/ERROR/DEGRADED) 중
    이번 Phase에서 실제로 구분 가능한 것만 사용한다. answer.startswith("[") 같은
    뭉뚱그린 문자열 검사 대신, 알려진 에러 접두사/키워드를 명시적으로 분류한다.

    판단 순서가 중요하다: Point 99처럼 Structured Router Validation이 걸러낸 입력은
    fallback_reason에 "왜 떨어졌는지"(예: 존재하지 않는 point_id)가 정확히 남아 있지만,
    그 뒤 Rule Router(dispatch)가 재시도하면서 만드는 AnalysisResult.error는 "date가
    없다"처럼 다른 이유를 말한다(Rule Router가 애초에 date를 못 찾았기 때문). 그래서
    fallback_reason을 AnalysisResult.error보다 먼저 확인해야 "존재하지 않는 Point였다"는
    진짜 원인이 "날짜 누락"이라는 다른 사유로 덮이지 않는다.
    """
    if answer.startswith(_OLLAMA_CONNECTION_FAILURE_PREFIX):
        return "ERROR", "LLM_CONNECTION_FAILURE"
    if answer.startswith(_OLLAMA_CALL_ERROR_PREFIX):
        return "ERROR", "LLM_CALL_ERROR"

    fallback_reason = trace.fallback_reason
    if fallback_reason is not None:
        if fallback_reason.startswith(_INVALID_DATE_FALLBACK_PREFIX):
            return "INVALID_INPUT", "INVALID_DATE"
        if fallback_reason.startswith(_INVALID_POINT_FALLBACK_PREFIX):
            return "INVALID_INPUT", "INVALID_POINT"

    if result.error is not None:
        is_missing_entity = any(
            keyword in result.error for keyword in ("찾지 못했습니다", "정보가", "필요합니다")
        )
        return ("INVALID_INPUT" if is_missing_entity else "ERROR"), (
            "MISSING_ENTITY" if is_missing_entity else "ANALYSIS_ERROR"
        )

    return "SUCCESS", None


def _extract_measurements(result) -> dict:
    """VALUE_LOOKUP처럼 단일 실측값이 명확한 경우만 구조화된 measurements로 노출한다.

    계획서 16절(Numeric Consistency) 원칙: Tool Raw Result -> Structured Measurements를
    명시적으로 비교 가능하게 만드는 것이 목적이므로, 구조가 복잡한 CAUSE_EXPLAIN/
    SENSITIVITY 결과까지 억지로 단일 수치로 뭉개지 않는다(analysis_result에 원본 그대로
    남아 있음). 단위는 데이터셋/코드 어디에도 정의돼 있지 않아 임의로 지어내지 않고 비워둔다.
    """
    data = result.data or {}
    actual_value = data.get("actual_value")
    if actual_value and actual_value.get("value") is not None:
        return {"etch_depth": {"value": actual_value["value"], "unit": None}}

    wafer_average = data.get("wafer_average")
    if wafer_average and wafer_average.get("value") is not None:
        return {"etch_depth": {"value": wafer_average["value"], "unit": None}}

    comparison = data.get("comparison")
    if comparison:
        current_value = (comparison.get("current") or {}).get("value")
        previous_value = (comparison.get("previous") or {}).get("value")
        if current_value is not None:
            return {
                "etch_depth_current": {"value": current_value, "unit": None},
                "etch_depth_previous": {"value": previous_value, "unit": None},
            }

    return {}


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
