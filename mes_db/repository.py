"""mes_db 조회 Repository.

이 계층의 책임은 "SQLAlchemy Model로 조회하고, 결과를 Python dict(또는 None)로
변환해 돌려주는 것"까지다. Agent/Tool과는 아직 연결하지 않는다(V4 Phase 6 이후).

ORM 객체를 그대로 반환하지 않고 dict로 변환하는 이유:
- Session이 닫힌 뒤에도 값을 안전하게 쓸 수 있어야 한다(ORM 객체는 detached
  상태에서 속성 접근 시 오류가 날 수 있다).
- 호출자(미래의 Agent Tool)가 SQLAlchemy를 몰라도 되게 한다 - dict는 그 자체로
  JSON 직렬화 가능하고, LangChain tool_result로 바로 쓸 수 있는 형태다.
- data_provenance/식별자 같은 "항상 확인해야 하는 필드"를 모든 반환값에서
  동일한 키로 노출해 호출자가 매번 다른 접근 방식을 익히지 않게 한다.

예외/빈 결과 처리 원칙:
- DB 연결 자체가 실패하면 MESConnectionError를 올린다(호출자가 복구 전략을
  달리 가져가야 하는 문제이므로 구분한다).
- 조회 대상이 존재하지 않으면(없는 lot_number, 없는 date 등) 예외를 올리지
  않고 None(단일 조회) 또는 빈 list(복수 조회)를 반환한다 - "존재하지 않음"은
  정상적인 결과 중 하나다.
- 잘못된 타입의 입력(예: lot_number에 문자열)은 MESInvalidInputError로 즉시
  구분한다 - 조회 결과가 없는 것과 입력 자체가 틀린 것을 섞지 않는다.
"""

from __future__ import annotations

import datetime

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from mes_db.db import get_session
from mes_db.models import Equipment, EquipmentEvent, Lot, Recipe, Wafer, YieldHistory


class MESConnectionError(RuntimeError):
    """DB 연결/쿼리 실행 자체가 실패했을 때 올린다 (조회 결과 없음과 구분)."""


class MESInvalidInputError(ValueError):
    """lot_number/process_date 등 입력값의 타입/형식이 잘못됐을 때 올린다."""


def _require_int(value, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise MESInvalidInputError(f"{field_name}은 int여야 합니다: {value!r}")
    return value


def _require_date(value, field_name: str) -> datetime.date:
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.date.fromisoformat(value)
        except ValueError as exc:
            raise MESInvalidInputError(
                f"{field_name}은 'YYYY-MM-DD' 형식 문자열이거나 date여야 합니다: {value!r}"
            ) from exc
    raise MESInvalidInputError(f"{field_name}은 str 또는 date여야 합니다: {value!r}")


def _equipment_to_dict(e: Equipment) -> dict:
    return {
        "equipment_id": e.equipment_id,
        "equipment_name": e.equipment_name,
        "equipment_type": e.equipment_type,
        "chamber_count": e.chamber_count,
        "install_date": e.install_date.isoformat() if e.install_date else None,
        "status": e.status,
        "data_provenance": e.data_provenance,
    }


def _recipe_to_dict(r: Recipe) -> dict:
    return {
        "recipe_id": r.recipe_id,
        "recipe_name": r.recipe_name,
        "process_type": r.process_type,
        "target_etch_depth_um": float(r.target_etch_depth_um) if r.target_etch_depth_um is not None else None,
        "version": r.version,
        "effective_from": r.effective_from.isoformat(),
        "data_provenance": r.data_provenance,
    }


def _lot_to_dict(l: Lot) -> dict:
    return {
        "lot_id": l.lot_id,
        "lot_number": l.lot_number,
        "equipment_id": l.equipment_id,
        "recipe_id": l.recipe_id,
        "process_date": l.process_date.isoformat(),
        "scenario_tag": l.scenario_tag,
        "lot_status": l.lot_status,
        "data_provenance": l.data_provenance,
    }


def _wafer_to_dict(w: Wafer) -> dict:
    return {
        "wafer_id": w.wafer_id,
        "lot_id": w.lot_id,
        "wafer_number": w.wafer_number,
        "wafer_slot_status": w.wafer_slot_status,
        "data_provenance": w.data_provenance,
    }


def _event_to_dict(ev: EquipmentEvent) -> dict:
    return {
        "event_id": ev.event_id,
        "equipment_id": ev.equipment_id,
        "lot_id": ev.lot_id,
        "event_type": ev.event_type,
        "severity": ev.severity,
        "event_timestamp": ev.event_timestamp.isoformat(),
        "description": ev.description,
        "data_provenance": ev.data_provenance,
    }


def _yield_to_dict(y: YieldHistory) -> dict:
    return {
        "yield_id": y.yield_id,
        "lot_id": y.lot_id,
        "total_wafers": y.total_wafers,
        "good_wafers": y.good_wafers,
        "yield_rate_percent": float(y.yield_rate_percent),
        "data_provenance": y.data_provenance,
    }


def _get_lot_row(session, lot_number: int) -> Lot | None:
    stmt = select(Lot).where(Lot.lot_number == lot_number)
    return session.execute(stmt).scalar_one_or_none()


def get_equipment(equipment_id: str) -> dict | None:
    """대응 SQL: SELECT * FROM equipment WHERE equipment_id = :equipment_id;"""
    if not isinstance(equipment_id, str):
        raise MESInvalidInputError(f"equipment_id는 str이어야 합니다: {equipment_id!r}")
    try:
        with get_session() as session:
            stmt = select(Equipment).where(Equipment.equipment_id == equipment_id)
            row = session.execute(stmt).scalar_one_or_none()
            return _equipment_to_dict(row) if row else None
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"equipment 조회 중 DB 오류: {exc}") from exc


def get_lot_by_number(lot_number: int) -> dict | None:
    """대응 SQL: SELECT * FROM lot WHERE lot_number = :lot_number;"""
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            row = _get_lot_row(session, lot_number)
            return _lot_to_dict(row) if row else None
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"lot 조회 중 DB 오류: {exc}") from exc


def get_lot_by_date(process_date) -> dict | None:
    """대응 SQL: SELECT * FROM lot WHERE process_date = :process_date;

    process_date는 'YYYY-MM-DD' 문자열 또는 datetime.date를 받는다. 공개
    데이터셋의 'YYYY_MM_DD' 형식과는 다르므로, 호출자가 변환해 넘겨야 한다
    (이 Repository는 Mock MES 날짜 형식만 책임진다).
    """
    date_value = _require_date(process_date, "process_date")
    try:
        with get_session() as session:
            stmt = select(Lot).where(Lot.process_date == date_value)
            row = session.execute(stmt).scalar_one_or_none()
            return _lot_to_dict(row) if row else None
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"lot(date) 조회 중 DB 오류: {exc}") from exc


def get_wafers_by_lot(lot_number: int) -> list[dict]:
    """대응 SQL:
    SELECT w.* FROM wafer w JOIN lot l ON l.lot_id = w.lot_id
    WHERE l.lot_number = :lot_number ORDER BY w.wafer_number;
    """
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            lot_row = _get_lot_row(session, lot_number)
            if lot_row is None:
                return []
            stmt = (
                select(Wafer)
                .where(Wafer.lot_id == lot_row.lot_id)
                .order_by(Wafer.wafer_number)
            )
            rows = session.execute(stmt).scalars().all()
            return [_wafer_to_dict(w) for w in rows]
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"wafer 조회 중 DB 오류: {exc}") from exc


def get_equipment_events_by_lot(lot_number: int) -> list[dict]:
    """대응 SQL:
    SELECT ev.* FROM equipment_event ev JOIN lot l ON l.lot_id = ev.lot_id
    WHERE l.lot_number = :lot_number ORDER BY ev.event_timestamp;
    """
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            lot_row = _get_lot_row(session, lot_number)
            if lot_row is None:
                return []
            stmt = (
                select(EquipmentEvent)
                .where(EquipmentEvent.lot_id == lot_row.lot_id)
                .order_by(EquipmentEvent.event_timestamp)
            )
            rows = session.execute(stmt).scalars().all()
            return [_event_to_dict(ev) for ev in rows]
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"equipment_event(lot) 조회 중 DB 오류: {exc}") from exc


def get_equipment_events_by_date(process_date) -> list[dict]:
    """대응 SQL:
    SELECT ev.* FROM equipment_event ev JOIN lot l ON l.lot_id = ev.lot_id
    WHERE l.process_date = :process_date ORDER BY ev.event_timestamp;

    Lot과 무관한 장비 레벨 이벤트(lot_id가 NULL인 row, 예: ROUTINE_PM)는
    특정 날짜에 귀속시킬 수 없으므로 이 함수의 대상에서 제외한다(Lot을 통한
    날짜 조회이기 때문).
    """
    date_value = _require_date(process_date, "process_date")
    try:
        with get_session() as session:
            stmt = select(Lot).where(Lot.process_date == date_value)
            lot_row = session.execute(stmt).scalar_one_or_none()
            if lot_row is None:
                return []
            stmt = (
                select(EquipmentEvent)
                .where(EquipmentEvent.lot_id == lot_row.lot_id)
                .order_by(EquipmentEvent.event_timestamp)
            )
            rows = session.execute(stmt).scalars().all()
            return [_event_to_dict(ev) for ev in rows]
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"equipment_event(date) 조회 중 DB 오류: {exc}") from exc


def get_recipe_by_lot(lot_number: int) -> dict | None:
    """대응 SQL:
    SELECT r.* FROM recipe r JOIN lot l ON l.recipe_id = r.recipe_id
    WHERE l.lot_number = :lot_number;
    """
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            lot_row = _get_lot_row(session, lot_number)
            if lot_row is None:
                return None
            stmt = select(Recipe).where(Recipe.recipe_id == lot_row.recipe_id)
            recipe_row = session.execute(stmt).scalar_one_or_none()
            return _recipe_to_dict(recipe_row) if recipe_row else None
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"recipe(lot) 조회 중 DB 오류: {exc}") from exc


def get_yield_by_lot(lot_number: int) -> dict | None:
    """대응 SQL:
    SELECT y.* FROM yield_history y JOIN lot l ON l.lot_id = y.lot_id
    WHERE l.lot_number = :lot_number;
    """
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            lot_row = _get_lot_row(session, lot_number)
            if lot_row is None:
                return None
            stmt = select(YieldHistory).where(YieldHistory.lot_id == lot_row.lot_id)
            yield_row = session.execute(stmt).scalar_one_or_none()
            return _yield_to_dict(yield_row) if yield_row else None
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"yield_history(lot) 조회 중 DB 오류: {exc}") from exc


def get_lot_summary(lot_number: int) -> dict | None:
    """Phase 4에서 터미널로 직접 실행한 4-way JOIN(lot+equipment+recipe+yield_history)을
    Repository 함수로 옮긴 것이다. 대응 SQL(mes_db/README.md 예제 1과 동일):

    SELECT l.lot_number, l.process_date, l.scenario_tag,
           e.equipment_name, r.recipe_name, y.yield_rate_percent
    FROM lot l
    JOIN equipment e ON e.equipment_id = l.equipment_id
    JOIN recipe r ON r.recipe_id = l.recipe_id
    JOIN yield_history y ON y.lot_id = l.lot_id
    WHERE l.lot_number = :lot_number;

    equipment_event는 이 JOIN에 포함하지 않는다(Lot당 이벤트가 0~N건이라
    1:1 요약에 끼워 넣으면 구조가 깨짐) - 필요하면 get_equipment_events_by_lot()을
    별도로 호출한다.

    반환: lot/equipment/recipe/yield 각각을 키로 묶은 dict, 또는 lot_number가
    존재하지 않으면 None.
    """
    lot_number = _require_int(lot_number, "lot_number")
    try:
        with get_session() as session:
            lot_row = _get_lot_row(session, lot_number)
            if lot_row is None:
                return None

            equipment_row = session.execute(
                select(Equipment).where(Equipment.equipment_id == lot_row.equipment_id)
            ).scalar_one_or_none()
            recipe_row = session.execute(
                select(Recipe).where(Recipe.recipe_id == lot_row.recipe_id)
            ).scalar_one_or_none()
            yield_row = session.execute(
                select(YieldHistory).where(YieldHistory.lot_id == lot_row.lot_id)
            ).scalar_one_or_none()

            return {
                "lot": _lot_to_dict(lot_row),
                "equipment": _equipment_to_dict(equipment_row) if equipment_row else None,
                "recipe": _recipe_to_dict(recipe_row) if recipe_row else None,
                "yield": _yield_to_dict(yield_row) if yield_row else None,
                "scenario_tag": lot_row.scenario_tag,
                "data_provenance": lot_row.data_provenance,
            }
    except SQLAlchemyError as exc:
        raise MESConnectionError(f"lot_summary 조회 중 DB 오류: {exc}") from exc
