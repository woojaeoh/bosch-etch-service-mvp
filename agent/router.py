from __future__ import annotations

from dataclasses import dataclass

from langchain_core.language_models.chat_models import BaseChatModel

from agent.prompts import STRUCTURED_ROUTER_PROMPT
from agent.schemas import ParsedQuery
from services.analyst.dispatcher import AnalysisContext, AnalysisResult, dispatch, route_question
from services.analyst.entity_parser import ParsedEntities, match_features_in_text
from services.analyst.intent_router import Intent, classify_intent


@dataclass
class RoutingTrace:
    """어떤 경로로 질문이 처리됐는지 UI/평가에서 확인할 수 있도록 남기는 기록."""

    used_structured_router: bool
    fallback_reason: str | None
    parsed_query: ParsedQuery | None
    rule_intent_for_debug: Intent | None = None


def _normalize_point(point: str | None) -> str | None:
    """LLM이 'Point_03', 'point 3', 'Point03' 등으로 쓸 수 있어 표준 'Point 03' 형식으로 정규화한다."""
    if point is None:
        return None
    digits = "".join(ch for ch in point if ch.isdigit())
    if not digits:
        return None
    return f"Point {int(digits):02d}"


def _validate_parsed_query(
    parsed: ParsedQuery, matched_features: list[str], ctx: AnalysisContext
) -> str | None:
    """structured output이 문법적으로는 성공해도 내용이 틀릴 수 있어 별도 검증한다.

    features는 LLM이 뽑은 원문 그대로가 아니라, 원본 질문에 검증된 entity_parser
    매칭 로직을 다시 돌린 matched_features로 검증한다(LLM은 정확한 컬럼명을
    모를 수 있으므로 "SourceRFReflectedPower"처럼 접두사만 말해도 정상 신호로 본다).

    검증 실패 시 실패 사유 문자열을 반환하고, 문제 없으면 None을 반환한다.
    """
    if parsed.date is not None and parsed.date not in ctx.available_dates:
        return f"존재하지 않는 날짜: {parsed.date}"

    # feature 매칭 실패는 SENSITIVITY에서만 치명적이다(분석 대상 feature가 없으면
    # 계산 불가). 다른 intent에서 features 언급은 RAG 키워드거나 부가정보일 수 있으므로
    # 매칭 실패해도 무시하고 진행한다(entities.features는 matched_features로만 채워짐).
    if parsed.intent == Intent.SENSITIVITY and parsed.features and not matched_features:
        return f"SENSITIVITY인데 LLM이 언급한 feature를 실제 컬럼과 매칭하지 못함: {parsed.features}"

    normalized_point = _normalize_point(parsed.point)
    if parsed.point is not None:
        if normalized_point is None:
            return f"point 형식을 해석할 수 없음: {parsed.point}"
        known_points = ctx.history_dataset["point_id"].unique()
        if normalized_point not in known_points:
            return f"존재하지 않는 point_id: {normalized_point}"

    if parsed.intent == Intent.UNKNOWN and (parsed.date or parsed.point or matched_features):
        return "intent=UNKNOWN이지만 entity가 채워져 있어 신뢰할 수 없음"

    if parsed.intent in (Intent.VALUE_LOOKUP, Intent.CHANGE_COMPARE, Intent.CAUSE_EXPLAIN):
        if not parsed.date or not normalized_point:
            return f"{parsed.intent.value}에 필요한 date/point가 비어 있음"

    if parsed.intent == Intent.SENSITIVITY and not matched_features:
        return "SENSITIVITY인데 features가 비어 있음"

    if parsed.intent == Intent.MES_LOOKUP and parsed.lot is None:
        return "MES_LOOKUP인데 lot_number가 비어 있음"

    return None


def _to_parsed_entities(
    parsed: ParsedQuery, matched_features: list[str], raw_question: str
) -> ParsedEntities:
    return ParsedEntities(
        date=parsed.date,
        lot_number=parsed.lot,
        wafer_number=parsed.wafer,
        point_id=_normalize_point(parsed.point),
        features=matched_features,
        raw_question=raw_question,
    )


def _route_with_rule_fallback(
    question: str, ctx: AnalysisContext, reason: str
) -> tuple[AnalysisResult, RoutingTrace]:
    result = route_question(question, ctx)
    return result, RoutingTrace(used_structured_router=False, fallback_reason=reason, parsed_query=None)


@dataclass
class ResolvedIntent:
    """Structured Router가 dispatch() 없이 확정한 intent/entity만 담는다.

    V4 Phase 2: Actual Tool Calling을 LLM이 선택한 Tool로 수행하려면 "Intent/Entity가
    확정된 시점"과 "그걸로 실제 분석을 실행하는 시점" 사이에 경계가 필요하다. 기존
    route_question_structured()는 이 둘이 한 함수 안에 묶여 있어(V4 Phase 0/1에서 식별한
    구조적 제약), Router/Validation/Rule Fallback 로직 자체는 한 글자도 바꾸지 않고
    _resolve_intent_and_entities()로 "확정" 부분만 뽑아 재사용한다.
    """

    intent: Intent
    entities: ParsedEntities
    trace: RoutingTrace
    fallback_result: AnalysisResult | None = None
    needs_rag: bool = False
    needs_mes: bool = False


def resolve_intent_and_entities(
    question: str, ctx: AnalysisContext, llm: BaseChatModel
) -> ResolvedIntent:
    """route_question_structured()와 완전히 동일한 Routing/Validation/Fallback 판단을 거쳐
    intent/entities만 확정한다.

    기존 route_question_structured()가 하던 일을 지우거나 중복 구현하지 않고, 이 함수가
    그 전반부(LLM 호출 -> validation -> rule fallback -> intent 승격 규칙)를 그대로
    수행한 뒤 route_question_structured()가 이 함수를 호출해 dispatch()만 추가하도록
    재배선한다(아래 route_question_structured() 참고). Rule Fallback이 일어난 경우
    _route_with_rule_fallback()가 이미 route_question()(dispatch 포함)까지 실행해 둔
    결과를 fallback_result에 담아, dispatch()를 다시 호출하지 않도록 한다(중복 실행 금지).
    """
    structured_llm = llm.with_structured_output(ParsedQuery, include_raw=True)
    prompt = STRUCTURED_ROUTER_PROMPT.format(question=question)

    try:
        raw_result = structured_llm.invoke(prompt)
    except Exception as exc:  # noqa: BLE001 - LLM 호출 실패는 전부 fallback 대상
        fallback_result, trace = _route_with_rule_fallback(question, ctx, f"LLM 호출 실패: {exc}")
        return ResolvedIntent(fallback_result.intent, fallback_result.entities, trace, fallback_result)

    parsing_error = raw_result.get("parsing_error")
    parsed = raw_result.get("parsed")
    if parsing_error is not None or parsed is None:
        fallback_result, trace = _route_with_rule_fallback(
            question, ctx, f"structured output 파싱 실패: {parsing_error}"
        )
        return ResolvedIntent(fallback_result.intent, fallback_result.entities, trace, fallback_result)

    # LLM이 언급한 feature 문구를 원본 질문 전체에 대해 검증된 매칭 로직으로 재확인한다.
    matched_features = match_features_in_text(question, ctx.feature_columns)

    validation_error = _validate_parsed_query(parsed, matched_features, ctx)
    if validation_error is not None:
        fallback_result, trace = _route_with_rule_fallback(question, ctx, validation_error)
        return ResolvedIntent(fallback_result.intent, fallback_result.entities, trace, fallback_result)

    entities = _to_parsed_entities(parsed, matched_features, question)

    # validation을 통과했으면 LLM의 intent 판단을 그대로 채택한다(계획서 취지: 판단을
    # LangChain/LLM 오케스트레이션에 맡김). Rule Router는 "주 라우터"가 아니라
    # validation 실패 시에만 개입하는 안전망이므로, 여기서는 결과를 바꾸지 않고
    # 디버깅/평가용 참고값으로만 rule_intent를 함께 기록한다.
    rule_intent = classify_intent(question, entities)

    # LLM은 needs_rag는 안정적으로 잡아내면서도 intent를 CAUSE_EXPLAIN/CHANGE_COMPARE 등
    # 단일 값으로만 고르는 경향이 있다. needs_rag=true이면서 구조화 분석 대상(date+point)이
    # 있으면 MIXED로 승격한다(dispatch()의 MIXED 처리는 CAUSE_EXPLAIN + needs_rag=True와
    # 동일하므로 안전). date/point가 없는 순수 지식 질문은 KNOWLEDGE_RAG로 그대로 둔다
    # (계획서 원칙: RAG는 구조화 분석 대상이 없을 때만 선택).
    #
    # V4 Phase 7: needs_mes도 동일한 승격 원칙을 따른다. "질문 유형(Intent)"과
    # "필요 데이터 소스(needs_rag/needs_mes)"를 분리한다는 설계 - MIXED라는 Intent
    # 이름 하나에 모든 조합 의미를 담지 않고, MIXED + needs_rag/needs_mes 플래그
    # 조합으로 Analysis/MES/RAG 중 필요한 조합을 표현한다(agent/tool_policy.py가
    # 이 플래그들을 보고 실제 allowed_tools를 동적으로 구성한다).
    #
    # 승격 대상("분석할 무언가가 있다")은 date+point(BOSCH 구조화 분석 대상) 또는
    # lot_number(MES 조회 대상) 중 하나라도 있으면 된다 - "Lot 3에서 RF 관련
    # 이벤트가 있었는지 보고, 관련 Troubleshooting 문서도 찾아줘"처럼 date/point
    # 없이 lot_number만으로 MES+RAG 조합을 요구하는 질문도 MIXED로 승격돼야
    # 하기 때문이다(V4 Phase 7에서 실제로 발견: has_structured_target을 date+point로만
    # 좁히면 이런 MES+RAG 질문이 MES_LOOKUP 단독으로 묶여 RAG Tool이 노출되지 않는다).
    has_structured_target = bool(entities.date and entities.point_id) or bool(entities.lot_number)
    if (parsed.needs_rag or parsed.needs_mes) and has_structured_target and parsed.intent != Intent.MIXED:
        intent = Intent.MIXED
    else:
        intent = parsed.intent

    trace = RoutingTrace(
        used_structured_router=True,
        fallback_reason=None,
        parsed_query=parsed,
        rule_intent_for_debug=rule_intent,
    )
    return ResolvedIntent(
        intent, entities, trace,
        needs_rag=parsed.needs_rag or intent == Intent.MIXED,
        needs_mes=parsed.needs_mes or intent == Intent.MES_LOOKUP,
    )


def route_question_structured(
    question: str, ctx: AnalysisContext, llm: BaseChatModel
) -> tuple[AnalysisResult, RoutingTrace]:
    """LangChain Structured Router로 질문을 분류하고, 실패 시 기존 Rule Router로 fallback한다.

    정책 (계획서 Day 3):
        LangChain Structured Router -> validation -> 문제 발생 시 -> 기존 Rule Router fallback

    Structured 경로가 성공하면 entity를 기존 dispatcher의 처리 함수에 그대로 넘겨
    분석 로직은 전혀 새로 작성하지 않는다(intent_router.classify_intent도 재사용해
    entity 기반 intent와 LLM intent가 어긋나지 않는지 이중 확인한다).

    V4 Phase 2: 이 함수는 기존과 동일하게 "확정 + dispatch 실행"을 한 번에 수행하는
    legacy/fallback 진입점으로 유지한다(Tool Calling 실패 시 agent/runtime.py가 이 함수를
    다시 불러 안전하게 되돌아간다). 정상 경로(Actual Tool Calling)는
    _resolve_intent_and_entities()만 먼저 호출해 dispatch() 실행 전에 분기한다.
    """
    resolved = resolve_intent_and_entities(question, ctx, llm)
    if resolved.fallback_result is not None:
        # rule fallback이 이미 일어난 경우, _route_with_rule_fallback()가 만든 result를
        # 다시 계산하지 않고 그대로 재사용한다(동일 분석 중복 실행 금지).
        return resolved.fallback_result, resolved.trace

    result = dispatch(resolved.entities, resolved.intent, ctx)
    return result, resolved.trace
