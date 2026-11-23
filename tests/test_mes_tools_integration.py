"""V4 Phase 6 MES Tool Integration Test (실제 Docker PostgreSQL 대상).

tests/test_mes_repository.py와 마찬가지로 실제 bosch-mes-postgres 컨테이너
(mes_db/schema.sql + seed.sql 적용 상태)를 대상으로 한다. 이 파일은 "Tool
경계까지 포함해" 실제로 동작하는지(= agent/mes_tools.py의 @tool 함수를
.invoke()로 직접 호출) 확인한다. DB가 없으면 skip된다.

실행:
    source venv/bin/activate
    docker ps --filter name=bosch-mes-postgres
    pytest tests/test_mes_tools_integration.py -s
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from agent import mes_tools  # noqa: E402
from mes_db.db import engine  # noqa: E402


def _db_available() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _db_available(),
    reason="bosch-mes-postgres 컨테이너에 연결할 수 없음 (mes_db/README.md 참고)",
)


def test_get_mes_lot_summary_tool_against_real_db():
    result = mes_tools.get_mes_lot_summary.invoke({"lot_number": 7})
    assert result["status"] == "SUCCESS"
    assert result["data"]["lot"]["scenario_tag"] == "HELIUM_BACKSIDE_FAULT"
    assert result["data"]["data_provenance"] == "MOCK_GENERATED"


def test_get_mes_equipment_events_tool_against_real_db():
    result = mes_tools.get_mes_equipment_events.invoke({"lot_number": 3})
    assert result["status"] == "SUCCESS"
    assert len(result["data"]) == 2
    assert all(e["event_type"] == "RF_REFLECTED_POWER_HIGH_ALARM" for e in result["data"])


def test_get_mes_recipe_tool_against_real_db():
    result = mes_tools.get_mes_recipe.invoke({"lot_number": 1})
    assert result["status"] == "SUCCESS"
    assert result["data"]["recipe_id"] == "RCP-BOSCH-STD-01"


def test_get_mes_yield_tool_against_real_db():
    result = mes_tools.get_mes_yield.invoke({"lot_number": 5})
    assert result["status"] == "SUCCESS"
    assert result["data"]["yield_rate_percent"] == 60.00


def test_get_mes_lot_summary_tool_not_found_against_real_db():
    result = mes_tools.get_mes_lot_summary.invoke({"lot_number": 9999})
    assert result["status"] == "NOT_FOUND"
    assert result["data"] is None


def test_date_to_lot_mapping_matches_mes_tool_result():
    """agent.mes_mapping이 가리키는 lot_number로 MES Tool을 불렀을 때 실제 DB와 일치하는지."""
    from agent.mes_mapping import resolve_lot_number_from_bosch_date

    lot_number = resolve_lot_number_from_bosch_date("2024_08_05")
    assert lot_number == 7

    result = mes_tools.get_mes_lot_summary.invoke({"lot_number": lot_number})
    assert result["status"] == "SUCCESS"
    assert result["data"]["lot"]["lot_number"] == 7


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-s"]))
