"""V4 Phase 1/6 Tool Policy 단위 테스트.

agent.tool_policy.ALLOWED_TOOLS_BY_INTENT가 agent/tools.py, agent/mes_tools.py의
실제 Tool 객체(dead code가 아니라 정의된 그 함수들)를 가리키고, 정책에서 의도적으로
제외한 Tool(get_feature_contributions)과 Intent별 경계가 실제로 지켜지는지 확인한다.
V4 Phase 6: MES_LOOKUP Intent와 MES Tool 4종이 다른 Intent로 새지 않는지(그 반대도)
검증한다. 실제 bind_tools()/LLM Tool Calling 연결 자체는 agent/tool_calling.py
쪽 테스트에서 검증하므로 여기서는 Policy 매핑만 본다.

실행:
    source venv/bin/activate
    pytest tests/test_tool_policy.py -s
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.mes_tools import ALL_MES_TOOLS  # noqa: E402
from agent.tool_policy import ALLOWED_TOOLS_BY_INTENT, get_allowed_tools  # noqa: E402
from agent.tools import ALL_TOOLS, get_feature_contributions  # noqa: E402
from services.analyst.intent_router import Intent  # noqa: E402


def test_every_allowed_tool_is_a_known_tool():
    known_names = {t.name for t in ALL_TOOLS} | {t.name for t in ALL_MES_TOOLS}
    for intent, tools in ALLOWED_TOOLS_BY_INTENT.items():
        for t in tools:
            assert t.name in known_names, f"{intent}에 알 수 없는 Tool {t.name}"


def test_value_lookup_allows_only_get_wafer_measurement():
    tools = get_allowed_tools(Intent.VALUE_LOOKUP)
    assert [t.name for t in tools] == ["get_wafer_measurement"]


def test_change_compare_allows_only_compare_etch_depth():
    tools = get_allowed_tools(Intent.CHANGE_COMPARE)
    assert [t.name for t in tools] == ["compare_etch_depth"]


def test_cause_explain_allows_only_analyze_etch_change():
    tools = get_allowed_tools(Intent.CAUSE_EXPLAIN)
    assert [t.name for t in tools] == ["analyze_etch_change"]


def test_sensitivity_allows_only_run_feature_sensitivity():
    tools = get_allowed_tools(Intent.SENSITIVITY)
    assert [t.name for t in tools] == ["run_feature_sensitivity"]


def test_knowledge_rag_allows_both_search_tools():
    names = {t.name for t in get_allowed_tools(Intent.KNOWLEDGE_RAG)}
    assert names == {"search_technical_documents", "search_troubleshooting_cases"}


def test_mixed_default_allows_only_analyze_etch_change():
    """V4 Phase 7: needs_rag/needs_mes를 명시하지 않으면 MIXED도 분석 Tool 1개만 허용한다
    (모든 Tool을 항상 노출하지 않는다는 원칙 - agent/tool_policy.get_allowed_tools() 참고)."""
    names = {t.name for t in get_allowed_tools(Intent.MIXED)}
    assert names == {"analyze_etch_change"}


def test_mixed_with_needs_rag_allows_analysis_and_rag_tools():
    names = {t.name for t in get_allowed_tools(Intent.MIXED, needs_rag=True)}
    assert names == {
        "analyze_etch_change",
        "search_technical_documents",
        "search_troubleshooting_cases",
    }


def test_mixed_with_needs_mes_allows_analysis_and_mes_tools():
    names = {t.name for t in get_allowed_tools(Intent.MIXED, needs_mes=True)}
    assert names == {
        "analyze_etch_change",
        "get_mes_lot_summary",
        "get_mes_equipment_events",
        "get_mes_recipe",
        "get_mes_yield",
    }


def test_mixed_with_needs_rag_and_needs_mes_allows_all_three_sources():
    names = {t.name for t in get_allowed_tools(Intent.MIXED, needs_rag=True, needs_mes=True)}
    assert names == {
        "analyze_etch_change",
        "search_technical_documents",
        "search_troubleshooting_cases",
        "get_mes_lot_summary",
        "get_mes_equipment_events",
        "get_mes_recipe",
        "get_mes_yield",
    }


def test_unknown_intent_allows_no_tools():
    assert get_allowed_tools(Intent.UNKNOWN) == []


def test_get_feature_contributions_excluded_from_every_intent():
    """analyze_etch_change와 기능이 겹쳐 일반 Intent에서는 노출하지 않기로 한 결정."""
    for intent in Intent:
        names = {t.name for t in get_allowed_tools(intent)}
        assert get_feature_contributions.name not in names


def test_undefined_intent_like_value_defaults_to_empty():
    """dict에 없는 키를 넣어도 예외 없이 빈 목록을 반환해야 한다."""
    assert get_allowed_tools("MES_NOT_DEFINED_YET") == []


def test_mes_lookup_allows_only_mes_tools():
    names = {t.name for t in get_allowed_tools(Intent.MES_LOOKUP)}
    assert names == {
        "get_mes_lot_summary",
        "get_mes_equipment_events",
        "get_mes_recipe",
        "get_mes_yield",
    }


def test_mes_tools_excluded_from_every_non_mes_intent_by_default():
    """MES_LOOKUP과 MIXED(needs_mes=True일 때)를 제외하면 MES Tool이 노출되지 않아야 한다.
    기본 호출(needs_mes=False)에서의 경계만 확인한다 - MIXED+needs_mes 조합은 별도 테스트."""
    mes_names = {t.name for t in ALL_MES_TOOLS}
    for intent in Intent:
        if intent == Intent.MES_LOOKUP:
            continue
        names = {t.name for t in get_allowed_tools(intent)}
        assert not (names & mes_names), f"{intent}에 MES Tool이 노출됨: {names & mes_names}"


def test_bosch_analysis_and_rag_tools_excluded_from_mes_lookup():
    """MES_LOOKUP에는 기존 BOSCH 분석/RAG Tool이 노출되지 않아야 한다."""
    bosch_names = {t.name for t in ALL_TOOLS}
    mes_lookup_names = {t.name for t in get_allowed_tools(Intent.MES_LOOKUP)}
    assert not (bosch_names & mes_lookup_names)
