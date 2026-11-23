from __future__ import annotations

import logging
import time
import uuid

from agent.context import get_analysis_context
from agent.llm import get_llm
from agent.router import RoutingTrace, resolve_intent_and_entities
from agent.schemas import AgentResponse
from agent.tool_calling import format_tool_analysis_result, run_tool_calling
from agent.tracing import AnalysisCallTrace, RetrievalTrace, ToolCallTrace
from services.analyst.dispatcher import AnalysisResult, dispatch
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
    (Structured Router -> Validation -> Tool Policy -> Actual Tool Calling ->
    (실패 시) Rule Fallback/legacy dispatch -> RAG -> Ollama)를 거치도록 통합한다
    (V3 계획서 Phase 1, V4 Phase 2). 분석 로직(services/analyst/*)과 Structured Router
    자체(agent/router.py)는 수정하지 않고 그대로 호출만 감싼다.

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

    V4 Phase 2: 정상 경로를
        Structured Router -> Validation -> Tool Policy -> Actual Tool Calling
        -> Tool Executor -> services/analyst 함수 실행 -> ToolCallTrace -> Final Answer
    로 바꾼다. Structured Router가 intent/entities를 확정(agent.router.resolve_intent_and_entities,
    기존 route_question_structured()의 전반부를 그대로 재사용)하면, dispatch()를 바로
    부르지 않고 먼저 agent.tool_calling.run_tool_calling()으로 Tool Policy가 허용한
    Tool만 LLM이 선택/실행하게 한다. 이게 실패하면(Tool Calling 불가 intent, LLM이 tool을
    고르지 않음, 모든 tool 실행 실패 등) services/analyst.dispatcher.dispatch()로 legacy
    fallback한다(기존 V1 분석 로직은 전혀 재구현하지 않고 그대로 재사용). Structured
    Router 자체가 Rule Fallback으로 넘어간 경우는 Tool Calling을 시도하지 않고 기존
    rule-router 결과를 그대로 쓴다(기존 V1 동작과 100% 동일).

    Phase 2(V3)에서 추가한 request_id 기반 추적을 유지한다:
    - structured_path_ms: intent/entity 확정 + (Tool Calling 또는 legacy dispatch) 전체 시간.
    - retrieval_ms / generation_ms: RAG 검색(legacy 경로에서만 별도 호출), Ollama 생성 시간.
    - total_ms: 전체 소요 시간.
    """
    t_start = time.perf_counter()

    ctx = get_analysis_context()
    llm = get_llm()

    t_structured_path_start = time.perf_counter()
    resolved = resolve_intent_and_entities(question, ctx, llm)

    analysis_calls: list[AnalysisCallTrace] = []
    tool_calls: list[ToolCallTrace] = []
    rag_chunks: list[dict] = []
    structured_text_override: str | None = None

    # V4 Phase 6: MES_LOOKUP은 예외적으로 Rule Fallback 경로에서도 Tool Calling을
    # 시도한다. Structured Router(LLM)가 date/point 같은 필드를 추측하는 경향과
    # 달리, Rule Fallback이 쓰는 services/analyst/entity_parser.parse_entities()는
    # "Lot 7"을 정규식으로 그대로 뽑으므로 lot_number만큼은 LLM보다 더 신뢰할 수
    # 있다. 다른 Intent(VALUE_LOOKUP 등)의 Rule Fallback 동작은 전혀 바꾸지 않는다 -
    # 이 조건은 result.intent == MES_LOOKUP && lot_number가 있을 때만 해당된다.
    mes_fallback_result = (
        resolved.fallback_result
        if resolved.fallback_result is not None
        and resolved.fallback_result.intent == Intent.MES_LOOKUP
        and resolved.fallback_result.entities.lot_number is not None
        else None
    )

    # _classify_outcome()에 넘길 trace. 기본은 resolved.trace(Structured Router의
    # 실제 Routing/Validation 결과)를 그대로 쓴다. MES Fallback 예외 경로에서
    # Tool Calling이 성공한 경우에만 아래에서 별도로 교체한다(바로 다음 설명 참고).
    classify_trace = resolved.trace

    if resolved.fallback_result is not None and mes_fallback_result is None:
        # Structured Router 자체가 이미 Rule Fallback으로 넘어간 경우(MES_LOOKUP
        # 예외 제외). Tool Calling은 시도하지 않고(Intent/Entity 신뢰도가 낮은
        # 상태이므로) 기존 V1 동작을 그대로 쓴다.
        result = resolved.fallback_result
        analysis_calls = _build_analysis_call_trace(result)
    else:
        tool_calling_intent = (
            mes_fallback_result.intent if mes_fallback_result is not None else resolved.intent
        )
        tool_calling_entities = (
            mes_fallback_result.entities if mes_fallback_result is not None else resolved.entities
        )
        tool_result, tool_rag_chunks, tool_calls, _llm_call_stats = run_tool_calling(
            question, tool_calling_intent, tool_calling_entities, llm,
            needs_rag=resolved.needs_rag, needs_mes=resolved.needs_mes,
        )
        if tool_result is not None:
            result = tool_result
            rag_chunks = tool_rag_chunks
            structured_text_override = format_tool_analysis_result(tool_result)
            if mes_fallback_result is not None:
                # MES Fallback 예외 경로: Structured Router가 애초에 실패한 이유
                # (resolved.trace.fallback_reason, 예: 날짜 hallucination으로 인한
                # "존재하지 않는 날짜")는 "그 시도"에 대한 실패 사유일 뿐, 그 뒤
                # Rule Fallback의 entity_parser가 lot_number를 정확히 뽑아 MES
                # Tool Calling이 실제로 성공한 이 결과와는 무관하다. 그대로 두면
                # _classify_outcome()이 과거의 fallback_reason을 보고 성공한
                # 결과를 INVALID_INPUT/INVALID_DATE로 잘못 분류한다(V4 Phase 6에서
                # 실제로 발견한 버그) - 그래서 이 경로에서만 fallback_reason을
                # 지운 trace로 교체한다.
                classify_trace = RoutingTrace(
                    used_structured_router=False, fallback_reason=None, parsed_query=None
                )
        elif tool_rag_chunks:
            # RAG tool만 성공하고 구조화 분석 데이터는 없는 경우(KNOWLEDGE_RAG 등).
            result = AnalysisResult(
                intent=tool_calling_intent, entities=tool_calling_entities, data={}, needs_rag=True
            )
            rag_chunks = tool_rag_chunks
        else:
            # Tool Calling이 아무 결과도 만들지 못함(allowed tool 없음/LLM이 선택 안 함/
            # 전부 실패) -> legacy dispatch()로 fallback. 분석 로직은 재구현하지 않는다.
            result = dispatch(tool_calling_entities, tool_calling_intent, ctx)
            analysis_calls = _build_analysis_call_trace(result)

    structured_path_ms = (time.perf_counter() - t_structured_path_start) * 1000

    retrieval_trace: RetrievalTrace | None = None
    retrieval_ms: float | None = None
    if rag_chunks:
        # Tool Calling 경로: search_* RAG tool의 latency를 ToolCallTrace에서 그대로 가져온다
        # (같은 검색을 다시 실행하지 않고, 이미 측정된 시간만 재사용).
        rag_tool_latencies = [
            tc.latency_ms for tc in tool_calls
            if tc.tool_name in ("search_technical_documents", "search_troubleshooting_cases")
            and tc.latency_ms is not None
        ]
        retrieval_ms = sum(rag_tool_latencies) if rag_tool_latencies else None
        retrieval_trace = RetrievalTrace(
            status="SUCCESS", query=question, sources=rag_chunks, latency_ms=retrieval_ms,
        )
    elif result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED) and not tool_calls:
        # Tool Calling을 아예 시도하지 않은 legacy fallback 경로에서만 RAG를 직접 호출한다.
        # (Tool Calling이 시도됐다면 search_* tool이 이미 retrieve()를 호출했으므로
        # 여기서 같은 검색을 중복 실행하지 않는다.)
        t_retrieval_start = time.perf_counter()
        rag_chunks = retrieve(question)
        retrieval_ms = (time.perf_counter() - t_retrieval_start) * 1000
        retrieval_trace = RetrievalTrace(
            status="SUCCESS" if rag_chunks else "EMPTY",
            query=question,
            sources=rag_chunks,
            latency_ms=retrieval_ms,
        )
    elif result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED):
        # Tool Calling을 시도했지만 RAG tool이 결과를 못 만든 경우(EMPTY/ERROR)도 기록한다.
        retrieval_trace = RetrievalTrace(status="EMPTY", query=question)
    else:
        retrieval_trace = RetrievalTrace(status="NOT_NEEDED", query=question)

    t_generation_start = time.perf_counter()
    answer = generate_response(
        question, result, rag_chunks=rag_chunks, structured_text_override=structured_text_override
    )
    generation_ms = (time.perf_counter() - t_generation_start) * 1000

    status, error_type = _classify_outcome(result, classify_trace, answer)
    status = _apply_multi_source_status(
        status, tool_calls, needs_rag=resolved.needs_rag, needs_mes=resolved.needs_mes
    )
    measurements = _extract_measurements(result)

    total_ms = (time.perf_counter() - t_start) * 1000

    return AgentResponse(
        request_id=request_id,
        question=question,
        answer=answer,
        intent=result.intent.value if result.intent else None,
        entities=_entities_to_dict(result.entities),
        routing_source="structured_router" if resolved.trace.used_structured_router else "rule_fallback",
        fallback_reason=resolved.trace.fallback_reason,
        analysis_calls=analysis_calls,
        tool_calls=tool_calls,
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


def _apply_multi_source_status(
    status: str, tool_calls: list[ToolCallTrace], needs_rag: bool, needs_mes: bool
) -> str:
    """V4 Phase 7: 여러 데이터 소스(ANALYSIS/MES_DB/RAG)가 함께 요청된 Multi-Source
    질문에서, 일부 소스만 실패했다고 전체를 ERROR로 만들지 않는다. 요청된 소스
    조합 중 1개 이상이 성공하고 1개 이상이 실패/누락이면 PARTIAL_SUCCESS로
    재분류한다. needs_rag/needs_mes가 둘 다 False인 단일 소스 질문은 이 함수가
    아무것도 바꾸지 않는다(기존 _classify_outcome() 결과를 그대로 유지) - 이번
    Phase가 건드리는 범위는 Multi-Source 질문뿐이다.
    """
    if not (needs_rag or needs_mes):
        return status
    if status not in ("SUCCESS", "ERROR"):
        return status

    requested_sources = {"ANALYSIS"}
    if needs_rag:
        requested_sources.add("RAG")
    if needs_mes:
        requested_sources.add("MES_DB")

    succeeded_sources = {
        tc.source_type for tc in tool_calls if tc.allowed and tc.status == "SUCCESS"
    }
    attempted_sources = {tc.source_type for tc in tool_calls if tc.allowed}

    missing_or_failed = requested_sources - succeeded_sources
    if not missing_or_failed:
        return "SUCCESS"
    if succeeded_sources and (succeeded_sources & requested_sources):
        return "PARTIAL_SUCCESS"
    if not attempted_sources:
        # Tool Calling이 아예 시도되지 않은 경우(legacy dispatch로 떨어진 케이스) -
        # 이미 _classify_outcome()이 판단한 상태를 그대로 믿는다.
        return status
    return "ERROR"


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
