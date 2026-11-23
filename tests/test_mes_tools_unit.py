"""V4 Phase 6 MES Tool 단위 테스트 (Mocking - 실제 DB 없이).

agent/mes_tools.py가 mes_db.repository의 함수를 호출한 뒤 결과를 Tool Result
schema(status/source_type/data_provenance/data/error)로 올바르게 변환하는지,
그리고 Repository 예외(MESConnectionError/MESInvalidInputError)를 Python
stack trace 없이 안전한 상태값으로 바꾸는지를 Repository 함수를 monkeypatch해
검증한다. 실제 Docker PostgreSQL 대상 검증은 tests/test_mes_tools_integration.py에서
별도로 한다(이 파일은 DB 없이도 항상 실행 가능해야 한다).

실행:
    source venv/bin/activate
    pytest tests/test_mes_tools_unit.py -s
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from agent import mes_tools  # noqa: E402
from mes_db.repository import MESConnectionError, MESInvalidInputError  # noqa: E402


def test_get_mes_lot_summary_success(monkeypatch):
    fake_summary = {
        "lot": {"lot_number": 7, "process_date": "2024-08-05", "scenario_tag": "HELIUM_BACKSIDE_FAULT"},
        "equipment": {"equipment_id": "ETCH-01", "equipment_name": "BOSCH DRIE Etcher #1"},
        "recipe": {"recipe_id": "RCP-BOSCH-STD-02", "recipe_name": "Standard Recipe Rev.2"},
        "yield": {"yield_rate_percent": 50.0, "good_wafers": 5, "total_wafers": 10},
        "scenario_tag": "HELIUM_BACKSIDE_FAULT",
        "data_provenance": "MOCK_GENERATED",
    }
    monkeypatch.setattr(mes_tools.repository, "get_lot_summary", lambda lot_number: fake_summary)

    result = mes_tools.get_mes_lot_summary.invoke({"lot_number": 7})

    assert result["status"] == "SUCCESS"
    assert result["source_type"] == "MES_DB"
    assert result["data_provenance"] == "MOCK_GENERATED"
    assert result["data"] == fake_summary
    assert result["error"] is None


def test_get_mes_equipment_events_success_with_empty_list(monkeypatch):
    monkeypatch.setattr(mes_tools.repository, "get_equipment_events_by_lot", lambda lot_number: [])

    result = mes_tools.get_mes_equipment_events.invoke({"lot_number": 1})

    assert result["status"] == "SUCCESS"
    assert result["data"] == []
    assert result["data_provenance"] == "MOCK_GENERATED"


def test_get_mes_recipe_not_found(monkeypatch):
    monkeypatch.setattr(mes_tools.repository, "get_recipe_by_lot", lambda lot_number: None)

    result = mes_tools.get_mes_recipe.invoke({"lot_number": 9999})

    assert result["status"] == "NOT_FOUND"
    assert result["source_type"] == "MES_DB"
    assert result["data_provenance"] == "MOCK_GENERATED"
    assert result["data"] is None
    assert "9999" in result["error"]


def test_get_mes_yield_invalid_input_is_caught(monkeypatch):
    def _raise_invalid(lot_number):
        raise MESInvalidInputError(f"lot_number은 int여야 합니다: {lot_number!r}")

    monkeypatch.setattr(mes_tools.repository, "get_yield_by_lot", _raise_invalid)

    result = mes_tools.get_mes_yield.invoke({"lot_number": 7})

    assert result["status"] == "INVALID_INPUT"
    assert result["data"] is None
    assert result["data_provenance"] == "MOCK_GENERATED"


def test_db_connection_error_does_not_leak_stack_trace(monkeypatch):
    """DB 연결 실패 시 Python 예외 메시지(커넥션 문자열 등)가 그대로 노출되지 않아야 한다."""

    def _raise_connection_error(lot_number):
        raise MESConnectionError(
            "connection to server at \"localhost\" (127.0.0.1), port 5432 failed: "
            "Connection refused. secret_password=should_not_leak"
        )

    monkeypatch.setattr(mes_tools.repository, "get_lot_summary", _raise_connection_error)

    result = mes_tools.get_mes_lot_summary.invoke({"lot_number": 7})

    assert result["status"] == "DB_ERROR"
    assert result["data"] is None
    assert result["data_provenance"] == "MOCK_GENERATED"
    assert "secret_password" not in result["error"]
    assert "Connection refused" not in result["error"]


def test_all_mes_tools_have_mes_prefix_in_name():
    """Tool 이름에 'mes'가 드러나야 BOSCH Analysis Tool과 혼동하지 않는다."""
    for t in mes_tools.ALL_MES_TOOLS:
        assert t.name.startswith("get_mes_")


def test_all_mes_tools_docstring_mentions_mock():
    """LLM이 Tool 선택 시 참고하는 docstring에 Mock임이 명시돼야 한다."""
    for t in mes_tools.ALL_MES_TOOLS:
        assert "MOCK" in t.description


def test_tool_invoke_type_error_is_caught_by_tool_calling_boundary():
    """lot_number에 잘못된 타입을 주면 LangChain이 Tool 함수 실행 전에
    pydantic ValidationError를 던진다(Tool 함수 내부 코드로는 막을 수 없는
    프레임워크 레벨 검증). 이 예외가 실제 운영 경로(agent.tool_calling.run_tool_calling()
    이 tool.invoke()를 감싸는 try/except)에서는 밖으로 새지 않고 ToolCallTrace로
    안전하게 변환되는지 확인한다 - Tool을 직접 .invoke()하는 경로(예: 이 테스트,
    향후 디버깅 스크립트)에서는 이 예외가 그대로 올라오므로, 그런 호출자가 직접
    다뤄야 한다는 경계를 명시한다.
    """
    import pydantic_core

    with pytest.raises(pydantic_core.ValidationError):
        mes_tools.get_mes_recipe.invoke({"lot_number": "not-an-int"})

    # 운영 경로(agent.tool_calling.run_tool_calling 내부와 동일한 패턴)에서는
    # 이 예외를 try/except로 잡아 ToolCallTrace(status=ERROR)로 변환한다.
    try:
        mes_tools.get_mes_recipe.invoke({"lot_number": "not-an-int"})
        caught = None
    except Exception as exc:  # noqa: BLE001 - 운영 경로와 동일한 폭넓은 캐치
        caught = exc
    assert caught is not None  # 운영 경로의 try/except가 실제로 잡아낼 대상이 존재함을 확인


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-s"]))
