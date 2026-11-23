"""V4 Phase 5 Integration Test — mes_db.repository.

Mock이 아니라 실제 Docker PostgreSQL(mes_db/README.md의 docker run으로 띄운
bosch-mes-postgres 컨테이너, mes_db/schema.sql + seed.sql이 적용된 상태)을
대상으로 한다. seed 데이터는 이 테스트를 위해 바꾸지 않고 Phase 4 seed.sql
그대로 사용한다 - 그래서 아래 검증값(Lot 3=RF_REFLECTED_POWER_HIGH 등)은
seed.sql의 실제 내용과 맞춘 것이다.

실행 전 준비:
    source venv/bin/activate
    docker ps --filter name=bosch-mes-postgres   # 컨테이너가 떠 있어야 함
    pytest tests/test_mes_repository.py -s

MES_DB_URL 환경변수를 지정하지 않으면 mes_db/db.py의 로컬 개발 기본값
(postgresql+psycopg://bosch_mes:bosch_mes_dev_pw@localhost:5432/bosch_mes)을 쓴다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from mes_db import repository  # noqa: E402
from mes_db.db import engine  # noqa: E402
from mes_db.repository import MESInvalidInputError  # noqa: E402


def _db_available() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - 연결 실패 사유는 무엇이든 skip 처리
        return False


pytestmark = pytest.mark.skipif(
    not _db_available(),
    reason="bosch-mes-postgres 컨테이너에 연결할 수 없음 (mes_db/README.md 참고해 먼저 실행)",
)


def test_db_connection_succeeds():
    with engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar_one()
    assert result == 1


def test_get_equipment_returns_known_row_with_provenance():
    result = repository.get_equipment("ETCH-01")
    assert result is not None
    assert result["equipment_id"] == "ETCH-01"
    assert result["equipment_type"] == "ICP_DRIE"
    assert result["data_provenance"] == "MOCK_GENERATED"


def test_get_equipment_unknown_id_returns_none():
    assert repository.get_equipment("ETCH-99-DOES-NOT-EXIST") is None


def test_get_lot_by_number_returns_known_scenario():
    result = repository.get_lot_by_number(3)
    assert result is not None
    assert result["lot_number"] == 3
    assert result["scenario_tag"] == "RF_REFLECTED_POWER_HIGH"
    assert result["data_provenance"] == "MOCK_GENERATED"


def test_get_lot_by_date_matches_get_lot_by_number():
    by_number = repository.get_lot_by_number(5)
    by_date = repository.get_lot_by_date("2024-07-19")
    assert by_number is not None and by_date is not None
    assert by_number["lot_id"] == by_date["lot_id"]
    assert by_date["scenario_tag"] == "PRESSURE_DRIFT"


def test_get_lot_by_number_nonexistent_returns_none():
    assert repository.get_lot_by_number(9999) is None


def test_get_wafers_by_lot_returns_ten_wafers_in_order():
    wafers = repository.get_wafers_by_lot(3)
    assert len(wafers) == 10
    assert [w["wafer_number"] for w in wafers] == list(range(1, 11))
    assert all(w["data_provenance"] == "MOCK_GENERATED" for w in wafers)


def test_get_wafers_by_lot_nonexistent_returns_empty_list():
    assert repository.get_wafers_by_lot(9999) == []


def test_get_equipment_events_by_lot_returns_seeded_alarms():
    events = repository.get_equipment_events_by_lot(3)
    assert len(events) == 2
    assert all(e["event_type"] == "RF_REFLECTED_POWER_HIGH_ALARM" for e in events)
    assert all(e["data_provenance"] == "MOCK_GENERATED" for e in events)


def test_get_equipment_events_by_lot_normal_lot_has_no_events():
    assert repository.get_equipment_events_by_lot(1) == []


def test_get_equipment_events_by_date_matches_by_lot():
    by_lot = repository.get_equipment_events_by_lot(7)
    by_date = repository.get_equipment_events_by_date("2024-08-05")
    assert len(by_date) == len(by_lot) == 1
    assert by_date[0]["event_type"] == "HELIUM_BACKSIDE_FAULT_ALARM"
    assert by_date[0]["severity"] == "CRITICAL"


def test_get_recipe_by_lot_returns_expected_recipe():
    recipe = repository.get_recipe_by_lot(1)
    assert recipe is not None
    assert recipe["recipe_id"] == "RCP-BOSCH-STD-01"

    recipe_after_change = repository.get_recipe_by_lot(9)
    assert recipe_after_change is not None
    assert recipe_after_change["recipe_id"] == "RCP-BOSCH-STD-02"


def test_get_yield_by_lot_returns_expected_rate():
    yield_result = repository.get_yield_by_lot(7)
    assert yield_result is not None
    assert yield_result["total_wafers"] == 10
    assert yield_result["good_wafers"] == 5
    assert yield_result["yield_rate_percent"] == 50.00
    assert yield_result["data_provenance"] == "MOCK_GENERATED"


def test_get_yield_by_lot_nonexistent_returns_none():
    assert repository.get_yield_by_lot(9999) is None


def test_get_lot_summary_joins_lot_equipment_recipe_yield():
    summary = repository.get_lot_summary(5)
    assert summary is not None
    assert summary["lot"]["lot_number"] == 5
    assert summary["equipment"]["equipment_id"] == "ETCH-02"
    assert summary["recipe"]["recipe_id"] == "RCP-BOSCH-STD-01"
    assert summary["yield"]["yield_rate_percent"] == 60.00
    assert summary["scenario_tag"] == "PRESSURE_DRIFT"
    assert summary["data_provenance"] == "MOCK_GENERATED"


def test_get_lot_summary_nonexistent_returns_none():
    assert repository.get_lot_summary(9999) is None


def test_invalid_lot_number_type_raises_invalid_input_error():
    with pytest.raises(MESInvalidInputError):
        repository.get_lot_by_number("not-an-int")


def test_invalid_date_format_raises_invalid_input_error():
    with pytest.raises(MESInvalidInputError):
        repository.get_lot_by_date("2024/07/19")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-s"]))
