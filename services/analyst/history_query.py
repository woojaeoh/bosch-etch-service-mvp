from __future__ import annotations

import pandas as pd


def get_actual_value(
    dataset: pd.DataFrame,
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict:
    """특정 date/point의 실측 si_etch를 조회한다.

    wafer_number가 지정되면 해당 wafer 값을 그대로 사용한다.
    지정되지 않으면 해당 date(=lot)의 모든 wafer 평균을 사용한다.
    """
    rows = dataset[(dataset["date"] == date) & (dataset["point_id"] == point_id)]
    if lot_number is not None:
        rows = rows[rows["lot_number"] == lot_number]

    if rows.empty:
        return {
            "date": date,
            "point_id": point_id,
            "wafer_number": wafer_number,
            "value": None,
            "n_wafers": 0,
            "is_lot_average": wafer_number is None,
        }

    if wafer_number is not None:
        rows = rows[rows["wafer_number"] == wafer_number]
        value = float(rows["si_etch"].iloc[0]) if not rows.empty else None
        n_wafers = 1 if value is not None else 0
    else:
        value = float(rows["si_etch"].mean())
        n_wafers = rows["wafer_number"].nunique()

    lot = int(rows["lot_number"].iloc[0]) if not rows.empty else lot_number

    return {
        "date": date,
        "lot_number": lot,
        "point_id": point_id,
        "wafer_number": wafer_number,
        "value": value,
        "n_wafers": n_wafers,
        "is_lot_average": wafer_number is None,
    }


def get_wafer_average(
    dataset: pd.DataFrame,
    date: str,
    lot_number: int,
    wafer_number: int,
) -> dict:
    """특정 Lot/Wafer의 89-point 평균 si_etch."""
    rows = dataset[
        (dataset["date"] == date)
        & (dataset["lot_number"] == lot_number)
        & (dataset["wafer_number"] == wafer_number)
    ]
    if rows.empty:
        return {
            "date": date,
            "lot_number": lot_number,
            "wafer_number": wafer_number,
            "mean": None,
            "std": None,
            "n_points": 0,
        }
    return {
        "date": date,
        "lot_number": lot_number,
        "wafer_number": wafer_number,
        "mean": float(rows["si_etch"].mean()),
        "std": float(rows["si_etch"].std()),
        "n_points": len(rows),
    }


def get_previous_available_date(
    available_dates: list[str],
    target_date: str,
) -> str | None:
    """target_date보다 이전이면서 실제 데이터가 존재하는 날짜 중 가장 최근 날짜.

    달력상 인접일이 아니라 '데이터가 존재하는 날짜' 기준 직전이다.
    (예: 07_02, 07_05, 07_17가 있으면 07_17의 직전은 07_05)
    """
    sorted_dates = sorted(available_dates)
    earlier = [d for d in sorted_dates if d < target_date]
    return earlier[-1] if earlier else None
