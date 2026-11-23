from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd
import xgboost as xgb

from services.analyst.comparison import compare_actual_values, compare_lot_regions
from services.analyst.entity_parser import ParsedEntities, parse_entities
from services.analyst.history_query import (
    get_actual_value,
    get_previous_available_date,
    get_wafer_average,
)
from services.analyst.intent_router import Intent, classify_intent
from services.analyst.point_change_analysis import analyze_point_change
from services.analyst.sensitivity_analysis import (
    rank_features_by_sensitivity,
    run_feature_sensitivity,
)
from services.analyst.shap_analysis import get_point_shap


@dataclass
class AnalysisContext:
    """Analyst dispatcher가 분석 함수를 호출하는 데 필요한 데이터/모델 묶음."""

    model: xgb.XGBRegressor
    history_dataset: pd.DataFrame
    point_feature_dataset: pd.DataFrame
    feature_columns: list[str]
    feature_ranges: dict
    available_dates: list[str]


@dataclass
class AnalysisResult:
    intent: Intent
    entities: ParsedEntities
    data: dict[str, Any]
    needs_rag: bool = False
    error: str | None = None


def route_question(question: str, ctx: AnalysisContext) -> AnalysisResult:
    """질문을 intent로 분류하고, 그 intent에 필요한 분석 함수만 호출한다.

    값 조회 질문에 SHAP/Sensitivity를 도는 등 불필요한 계산을 피하고,
    "왜?" 질문이라도 구체적 대상(date/point 등)이 있으면 RAG가 아니라
    구조화 분석(CAUSE_EXPLAIN)으로 먼저 처리한다.
    """
    entities = parse_entities(question, ctx.available_dates, ctx.feature_columns)
    intent = classify_intent(question, entities)
    return dispatch(entities, intent, ctx)


def dispatch(entities: ParsedEntities, intent: Intent, ctx: AnalysisContext) -> AnalysisResult:
    """intent/entities가 이미 정해진 상태에서 해당 분석 함수만 호출한다.

    route_question()의 본체이자, agent/router.py의 LangChain Structured Router처럼
    엔티티 추출을 다른 방식(LLM 등)으로 수행하는 호출자를 위한 공개 진입점이다.
    """
    if intent == Intent.VALUE_LOOKUP:
        return _handle_value_lookup(entities, ctx, intent)

    if intent == Intent.CHANGE_COMPARE:
        return _handle_change_compare(entities, ctx, intent)

    if intent == Intent.CAUSE_EXPLAIN:
        return _handle_cause_explain(entities, ctx, intent)

    if intent == Intent.SENSITIVITY:
        return _handle_sensitivity(entities, ctx, intent)

    if intent == Intent.KNOWLEDGE_RAG:
        return AnalysisResult(intent=intent, entities=entities, data={}, needs_rag=True)

    if intent == Intent.MIXED:
        cause_result = _handle_cause_explain(entities, ctx, intent)
        cause_result.needs_rag = True
        return cause_result

    if intent == Intent.MES_LOOKUP:
        # V4 Phase 6: MES_LOOKUP은 Mock MES DB(PostgreSQL) 조회 전용 Intent라
        # 이 함수(BOSCH 공개 데이터셋 분석)가 처리할 대상이 없다. dispatch()는
        # BOSCH 분석 로직만 담당하므로 여기서 새로 MES 조회를 구현하지 않고,
        # Intent를 UNKNOWN으로 덮어쓰지도 않는다(원인이 가려지지 않도록) - 대신
        # "legacy dispatch에서는 MES Tool Calling만 지원한다"는 사실을 명시적
        # error로 남긴다. 정상 경로에서는 agent/tool_calling.run_tool_calling()이
        # MES Tool을 직접 호출하므로 여기까지 오지 않는다(Tool Calling 자체가
        # 실패해 이 legacy fallback까지 떨어진 경우에만 보이는 메시지다).
        return AnalysisResult(
            intent=intent,
            entities=entities,
            data={},
            error="MES_LOOKUP은 Mock MES DB Tool Calling으로만 처리됩니다. (legacy dispatch 미지원)",
        )

    return AnalysisResult(
        intent=Intent.UNKNOWN,
        entities=entities,
        data={},
        error="질문에서 날짜/Point/Feature 등 분석 대상을 찾지 못했습니다.",
    )


def _handle_value_lookup(
    entities: ParsedEntities, ctx: AnalysisContext, intent: Intent
) -> AnalysisResult:
    if entities.point_id and entities.date:
        result = get_actual_value(
            ctx.history_dataset,
            entities.date,
            entities.point_id,
            entities.lot_number,
            entities.wafer_number,
        )
        return AnalysisResult(intent=intent, entities=entities, data={"actual_value": result})

    if entities.date and entities.lot_number is not None and entities.wafer_number is not None:
        result = get_wafer_average(
            ctx.history_dataset, entities.date, entities.lot_number, entities.wafer_number
        )
        return AnalysisResult(intent=intent, entities=entities, data={"wafer_average": result})

    return AnalysisResult(
        intent=intent,
        entities=entities,
        data={},
        error=(
            "값 조회에는 (date + point) 또는 (date + lot + wafer) 조합이 필요합니다. "
            "질문에서 날짜를 찾지 못했습니다."
        ),
    )


def _handle_change_compare(
    entities: ParsedEntities, ctx: AnalysisContext, intent: Intent
) -> AnalysisResult:
    if entities.point_id and entities.date:
        previous_date = get_previous_available_date(ctx.available_dates, entities.date)
        if previous_date is None:
            return AnalysisResult(
                intent=intent,
                entities=entities,
                data={},
                error=f"{entities.date}보다 이전 비교 가능한 날짜가 없습니다.",
            )
        current = get_actual_value(
            ctx.history_dataset,
            entities.date,
            entities.point_id,
            entities.lot_number,
            entities.wafer_number,
        )
        previous = get_actual_value(
            ctx.history_dataset,
            previous_date,
            entities.point_id,
            entities.lot_number,
            entities.wafer_number,
        )
        comparison = compare_actual_values(current, previous)
        return AnalysisResult(intent=intent, entities=entities, data={"comparison": comparison})

    return AnalysisResult(
        intent=intent,
        entities=entities,
        data={},
        error="비교에 필요한 date/point 정보를 찾지 못했습니다. (Lot 간 비교는 추후 확장 예정)",
    )


def _handle_cause_explain(
    entities: ParsedEntities, ctx: AnalysisContext, intent: Intent
) -> AnalysisResult:
    if not (entities.date and entities.point_id):
        return AnalysisResult(
            intent=intent,
            entities=entities,
            data={},
            error="원인 분석에 필요한 date/point 정보를 찾지 못했습니다.",
        )

    result = analyze_point_change(
        ctx.model,
        ctx.history_dataset,
        ctx.point_feature_dataset,
        ctx.feature_columns,
        ctx.feature_ranges,
        ctx.available_dates,
        entities.date,
        entities.point_id,
        lot_number=entities.lot_number,
        wafer_number=entities.wafer_number,
    )
    if result is None or "error" in result:
        return AnalysisResult(
            intent=intent,
            entities=entities,
            data=result or {},
            error=(result or {}).get("error", "원인 분석에 실패했습니다."),
        )
    return AnalysisResult(intent=intent, entities=entities, data=result)


def _handle_sensitivity(
    entities: ParsedEntities, ctx: AnalysisContext, intent: Intent
) -> AnalysisResult:
    missing = []
    if not entities.date:
        missing.append("날짜(예: 7월 9일)")
    if not entities.point_id:
        missing.append("Point 번호(예: Point 3)")
    if not entities.features:
        missing.append("Feature 이름")
    if missing:
        return AnalysisResult(
            intent=intent,
            entities=entities,
            data={},
            error=(
                "Sensitivity 분석에는 날짜/Point/Feature 정보가 모두 필요합니다. "
                f"빠진 정보: {', '.join(missing)}"
            ),
        )

    if len(entities.features) == 1:
        target_feature = entities.features[0]
        result = run_feature_sensitivity(
            ctx.model,
            ctx.point_feature_dataset,
            ctx.feature_columns,
            ctx.feature_ranges,
            entities.date,
            entities.point_id,
            target_feature,
            lot_number=entities.lot_number,
            wafer_number=entities.wafer_number,
        )
        if result is None:
            return AnalysisResult(
                intent=intent,
                entities=entities,
                data={},
                error="해당 date/point 조합의 데이터를 찾지 못했습니다.",
            )
        return AnalysisResult(intent=intent, entities=entities, data={"sensitivity": result})

    # 여러 feature가 동시에 매칭된 경우(예: "Heater2Temp 관련 feature") 전부 비교한다.
    comparison_df = rank_features_by_sensitivity(
        ctx.model,
        ctx.point_feature_dataset,
        ctx.feature_columns,
        ctx.feature_ranges,
        entities.date,
        entities.point_id,
        candidate_features=entities.features,
        lot_number=entities.lot_number,
        wafer_number=entities.wafer_number,
    )
    if comparison_df.empty:
        return AnalysisResult(
            intent=intent,
            entities=entities,
            data={},
            error="해당 date/point 조합의 데이터를 찾지 못했습니다.",
        )
    return AnalysisResult(
        intent=intent,
        entities=entities,
        data={
            "sensitivity_comparison": comparison_df,
            "date": entities.date,
            "point_id": entities.point_id,
        },
    )
