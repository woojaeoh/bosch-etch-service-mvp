from __future__ import annotations

from agent.mes_tools import (
    get_mes_equipment_events,
    get_mes_lot_summary,
    get_mes_recipe,
    get_mes_yield,
)
from agent.tools import (
    analyze_etch_change,
    compare_etch_depth,
    get_wafer_measurement,
    run_feature_sensitivity,
    search_technical_documents,
    search_troubleshooting_cases,
)
from services.analyst.intent_router import Intent

# Tool Policy: Intent별로 LLM이 선택할 수 있는 Tool을 제한한다.
# "자유 ReAct" 금지 - 여기 없는 Tool은 해당 Intent에서 절대 선택되지 않는다.
#
# get_feature_contributions(SHAP 단독 조회)는 현재 어떤 allowed 목록에도 없다.
# analyze_etch_change(CAUSE_EXPLAIN 본체)가 내부적으로 이미 SHAP 비교를 포함하므로
# 기능이 겹친다. 별도 SHAP 전용 사용자 요구가 생기면 그때 다시 검토한다.
#
# MES_LOOKUP(V4 Phase 6 신설 Intent)에는 4개 MES Tool만 allowed로 둔다. BOSCH
# Analysis Tool/RAG Tool은 여기 없음 - MES_LOOKUP은 Si Etch Depth 실측값이 아니라
# Mock MES DB(장비/Recipe/이벤트/수율) 조회만을 위한 Intent이기 때문이다(기존
# VALUE_LOOKUP 등의 의미를 그대로 유지하기 위해 별도 Intent로 분리했다 - Phase 6
# Intent 분석 보고 참고).
ALLOWED_TOOLS_BY_INTENT = {
    Intent.VALUE_LOOKUP: [get_wafer_measurement],
    Intent.CHANGE_COMPARE: [compare_etch_depth],
    Intent.CAUSE_EXPLAIN: [analyze_etch_change],
    Intent.SENSITIVITY: [run_feature_sensitivity],
    Intent.KNOWLEDGE_RAG: [search_technical_documents, search_troubleshooting_cases],
    Intent.MIXED: [
        analyze_etch_change,
        search_technical_documents,
        search_troubleshooting_cases,
    ],
    Intent.MES_LOOKUP: [
        get_mes_lot_summary,
        get_mes_equipment_events,
        get_mes_recipe,
        get_mes_yield,
    ],
    Intent.UNKNOWN: [],
}

_MES_TOOLS = [get_mes_lot_summary, get_mes_equipment_events, get_mes_recipe, get_mes_yield]
_RAG_TOOLS = [search_technical_documents, search_troubleshooting_cases]


def get_allowed_tools(intent: Intent, needs_rag: bool = False, needs_mes: bool = False) -> list:
    """해당 Intent에서 LLM이 선택할 수 있는 Tool 목록을 반환한다.

    정의되지 않은 Intent는 빈 목록(Tool Calling 불가)으로 취급한다.

    V4 Phase 7: Intent.MIXED에서만 needs_rag/needs_mes 플래그로 "필요한 데이터
    소스 조합"을 추가로 좁힌다(모든 Tool을 항상 노출하는 방식은 피함). "질문
    유형(Intent=MIXED)"과 "필요 소스(needs_rag/needs_mes)"를 분리한다는 설계 -
    MIXED는 항상 analyze_etch_change(구조화 분석 대상이 있다는 전제)를 포함하고,
    needs_rag가 true일 때만 RAG Tool 2종을, needs_mes가 true일 때만 MES Tool
    4종을 추가로 더한다. 다른 Intent(VALUE_LOOKUP 등)는 이 플래그와 무관하게
    항상 고정된 allowed_tools를 그대로 쓴다.
    """
    base = ALLOWED_TOOLS_BY_INTENT.get(intent, [])
    if intent != Intent.MIXED:
        return base

    tools = [analyze_etch_change]
    if needs_rag:
        tools.extend(_RAG_TOOLS)
    if needs_mes:
        tools.extend(_MES_TOOLS)
    return tools
