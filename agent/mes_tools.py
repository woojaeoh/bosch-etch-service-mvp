"""V4 Phase 6: MES-like Mock DB를 조회하는 LangChain Tool 4종.

흐름: User Question -> Structured Router -> Tool Policy -> Tool-Calling LLM
-> (이 파일의 Tool) -> mes_db.repository -> SQLAlchemy -> PostgreSQL -> Tool Result.

이 Tool들은 Repository 함수를 그대로 호출하는 얇은 어댑터다. LLM이 SQL을
직접 작성/실행하지 않는다 - Tool 내부는 항상 mes_db.repository의 이미 정의된
함수만 호출한다. 반환은 agent/tools.py(BOSCH Analysis Tool)의 패턴과 마찬가지로
JSON-like dict이지만, 출처가 다른 Mock DB라는 점을 Tool Result에 항상 명시한다
(Multi-Source로 합칠 때 BOSCH 분석/RAG 결과와 혼동되지 않도록).
"""

from __future__ import annotations

from langchain_core.tools import tool

from mes_db.repository import MESConnectionError, MESInvalidInputError

# repository 모듈을 함수 단위로 import하면 테스트에서 monkeypatch하기 어려우므로
# 모듈 자체를 가져와 속성으로 호출한다(mes_db.repository.get_lot_summary 등).
from mes_db import repository

_SOURCE_TYPE = "MES_DB"
_PROVENANCE = "MOCK_GENERATED"


def _success_result(data) -> dict:
    return {
        "status": "SUCCESS",
        "source_type": _SOURCE_TYPE,
        "data_provenance": _PROVENANCE,
        "data": data,
        "error": None,
    }


def _not_found_result(lot_number: int) -> dict:
    return {
        "status": "NOT_FOUND",
        "source_type": _SOURCE_TYPE,
        "data_provenance": _PROVENANCE,
        "requested": {"lot_number": lot_number},
        "data": None,
        "error": f"lot_number={lot_number}에 해당하는 Mock MES 레코드를 찾지 못했습니다.",
    }


def _invalid_input_result(lot_number, exc: Exception) -> dict:
    return {
        "status": "INVALID_INPUT",
        "source_type": _SOURCE_TYPE,
        "data_provenance": _PROVENANCE,
        "requested": {"lot_number": lot_number},
        "data": None,
        "error": str(exc),
    }


def _db_error_result(lot_number, exc: Exception) -> dict:
    # Repository의 MESConnectionError(SQLAlchemy 예외를 감싼 것)를 여기서 다시
    # str()로만 노출한다 - Python traceback이나 내부 커넥션 문자열이 최종 Agent
    # 응답까지 그대로 올라가지 않도록 Tool 경계에서 한 번 더 걸러낸다.
    return {
        "status": "DB_ERROR",
        "source_type": _SOURCE_TYPE,
        "data_provenance": _PROVENANCE,
        "requested": {"lot_number": lot_number},
        "data": None,
        "error": "MES DB 조회 중 오류가 발생했습니다. (DB 연결 상태를 확인하세요)",
    }


def _call_repository(lot_number: int, repo_func) -> dict:
    """공통 호출 경로: Repository 함수를 부르고 (NOT_FOUND/INVALID_INPUT/DB_ERROR/SUCCESS)로 분류한다."""
    try:
        result = repo_func(lot_number)
    except MESInvalidInputError as exc:
        return _invalid_input_result(lot_number, exc)
    except MESConnectionError as exc:
        return _db_error_result(lot_number, exc)

    if result is None:
        return _not_found_result(lot_number)
    return _success_result(result)


@tool
def get_mes_lot_summary(lot_number: int) -> dict:
    """Use this tool to retrieve structured MOCK MES lot summary(equipment/recipe/yield/scenario) for a specific lot.

    MES(제조실행시스템) Mock DB에서 특정 Lot의 장비/Recipe/수율/시나리오 맥락을
    한 번에 조회한다. BOSCH 공개 데이터셋의 Si Etch Depth 실측값과는 다른 출처
    (Mock PostgreSQL DB)의 정보이며, 모든 값은 data_provenance='MOCK_GENERATED'다.

    입력: lot_number(정수, 예: 7). 날짜가 아니라 Lot 번호를 그대로 받는다.
    반환: {status, source_type='MES_DB', data_provenance='MOCK_GENERATED', data, error}
    status는 SUCCESS | NOT_FOUND | INVALID_INPUT | DB_ERROR 중 하나다.
    data가 있으면 lot/equipment/recipe/yield/scenario_tag를 담은 dict다.
    """
    return _call_repository(lot_number, repository.get_lot_summary)


@tool
def get_mes_equipment_events(lot_number: int) -> dict:
    """Use this tool to retrieve structured MOCK MES equipment events for a specific lot.

    특정 Lot을 처리하는 동안 발생한 설비 알람/이벤트(예: PRESSURE_DRIFT_ALARM)를
    Mock MES DB에서 조회한다. 실제 설비 이력이 아니라 가상으로 구성된 데이터이며,
    모든 값은 data_provenance='MOCK_GENERATED'다.

    입력: lot_number(정수).
    반환: {status, source_type='MES_DB', data_provenance='MOCK_GENERATED', data, error}
    status는 SUCCESS | NOT_FOUND | INVALID_INPUT | DB_ERROR 중 하나다. 이벤트가
    0건이면 NOT_FOUND가 아니라 SUCCESS에 빈 리스트를 담아 반환한다(이벤트가 없는
    것은 정상 상태이지 조회 실패가 아니다).
    """
    try:
        events = repository.get_equipment_events_by_lot(lot_number)
    except MESInvalidInputError as exc:
        return _invalid_input_result(lot_number, exc)
    except MESConnectionError as exc:
        return _db_error_result(lot_number, exc)
    return _success_result(events)


@tool
def get_mes_recipe(lot_number: int) -> dict:
    """Use this tool to retrieve the MOCK MES recipe applied to a specific lot.

    특정 Lot에 적용된 Recipe(공정 파라미터 세트) 정보를 Mock MES DB에서
    조회한다. 실제 Recipe 이력이 아니라 가상으로 구성된 데이터이며, 모든 값은
    data_provenance='MOCK_GENERATED'다.

    입력: lot_number(정수).
    반환: {status, source_type='MES_DB', data_provenance='MOCK_GENERATED', data, error}
    status는 SUCCESS | NOT_FOUND | INVALID_INPUT | DB_ERROR 중 하나다.
    """
    return _call_repository(lot_number, repository.get_recipe_by_lot)


@tool
def get_mes_yield(lot_number: int) -> dict:
    """Use this tool to retrieve the MOCK MES yield record for a specific lot.

    특정 Lot의 Mock 수율(Yield) 정보를 Mock MES DB에서 조회한다. 공개 데이터셋에는
    없는 정보이며, 실제 수율이 아니라 scenario_tag에 맞춰 사람이 채운 가상 값이다.
    모든 값은 data_provenance='MOCK_GENERATED'다.

    입력: lot_number(정수).
    반환: {status, source_type='MES_DB', data_provenance='MOCK_GENERATED', data, error}
    status는 SUCCESS | NOT_FOUND | INVALID_INPUT | DB_ERROR 중 하나다.
    """
    return _call_repository(lot_number, repository.get_yield_by_lot)


ALL_MES_TOOLS = [
    get_mes_lot_summary,
    get_mes_equipment_events,
    get_mes_recipe,
    get_mes_yield,
]
