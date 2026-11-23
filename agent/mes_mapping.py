"""BOSCH 공개 데이터셋의 date(YYYY_MM_DD) <-> MES Mock DB의 lot_number 매핑.

V4 Phase 4 seed.sql이 "공개 데이터셋 10개 날짜 = lot_number 1~10"으로 표기만
맞춰 설계했으므로(실제 설비/공정 연동이 아님), 이 매핑은 PostgreSQL의 lot
테이블(process_date 컬럼)을 조회해서 결정한다 - LLM이 날짜를 보고 lot_number를
추론하게 하지 않는다. 이 매핑이 가리키는 것은 Mock 통합 키일 뿐, 실제 BOSCH
내부 MES 연계를 의미하지 않는다.
"""

from __future__ import annotations

from mes_db import repository


def resolve_lot_number_from_bosch_date(bosch_date: str) -> int | None:
    """BOSCH 공개 데이터셋 날짜 형식('YYYY_MM_DD')을 Mock MES lot_number로 변환한다.

    Mock DB에 해당 날짜의 lot이 없으면 None을 반환한다(존재하지 않는 매핑을
    임의로 추측해 만들지 않는다).
    """
    try:
        process_date = bosch_date.replace("_", "-")
    except AttributeError:
        return None

    lot = repository.get_lot_by_date(process_date)
    return lot["lot_number"] if lot else None


def resolve_bosch_date_from_lot_number(lot_number: int) -> str | None:
    """Mock MES lot_number를 BOSCH 공개 데이터셋 날짜 형식('YYYY_MM_DD')으로 변환한다
    (resolve_lot_number_from_bosch_date()의 역방향).

    PostgreSQL의 lot.process_date를 조회해서 결정하며, LLM이 lot_number를 보고
    날짜를 추론하게 하지 않는다. 해당 lot_number가 없으면 None을 반환한다.
    """
    if isinstance(lot_number, bool) or not isinstance(lot_number, int):
        return None

    lot = repository.get_lot_by_number(lot_number)
    if lot is None:
        return None
    return lot["process_date"].replace("-", "_")
