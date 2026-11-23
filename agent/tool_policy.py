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
# Intent 분석 보고 참고). 다른 Intent의 allowed_tools에는 MES Tool을 추가하지
# 않는다 - Multi-Source 결합(BOSCH+MES+RAG 동시 호출)은 Phase 7 이후 범위다.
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


def get_allowed_tools(intent: Intent) -> list:
    """해당 Intent에서 LLM이 선택할 수 있는 Tool 목록을 반환한다.

    정의되지 않은 Intent는 빈 목록(Tool Calling 불가)으로 취급한다.
    """
    return ALLOWED_TOOLS_BY_INTENT.get(intent, [])
