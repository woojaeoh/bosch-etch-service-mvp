from __future__ import annotations

import pandas as pd

MAX_LOT_COMPARISON = 4


def filter_by_date_lot(
    dataset: pd.DataFrame,
    date_lot_pairs: list[tuple[str, int]],
) -> pd.DataFrame:
    """dataset에서 선택된 (date, lot_number) 조합만 남긴다."""
    if not date_lot_pairs:
        return dataset.iloc[0:0]
    mask = pd.Series(False, index=dataset.index)
    for date, lot_number in date_lot_pairs:
        mask |= (dataset["date"] == date) & (dataset["lot_number"] == lot_number)
    return dataset[mask].copy()


def get_common_wafer_numbers(df: pd.DataFrame) -> list[int]:
    """선택된 모든 (date, lot) 그룹에 공통으로 존재하는 wafer_number 목록."""
    if df.empty:
        return []
    groups = df.groupby(["date", "lot_number"])["wafer_number"].apply(set)
    common = set.intersection(*groups.tolist()) if len(groups) else set()
    return sorted(common)


def get_global_color_range(
    df: pd.DataFrame, value_col: str = "si_etch"
) -> tuple[float, float]:
    """여러 Lot을 비교할 때 동일한 color scale을 쓰기 위한 global min/max."""
    values = df[value_col].dropna()
    if values.empty:
        return (0.0, 1.0)
    return float(values.min()), float(values.max())


def get_point_trend(
    dataset: pd.DataFrame,
    point_id: str,
    wafer_number: int | None,
) -> pd.DataFrame:
    """특정 Point의 날짜별 추세.

    wafer_number가 지정되면 해당 wafer만 사용한다 (기본 모드).
    None이면 해당 Day/Lot 내 전체 wafer의 평균 +- 표준편차를 계산한다.
    """
    point_rows = dataset[dataset["point_id"] == point_id]

    if wafer_number is not None:
        trend = (
            point_rows[point_rows["wafer_number"] == wafer_number]
            .sort_values("date")[["date", "lot_number", "wafer_number", "si_etch"]]
            .rename(columns={"si_etch": "value"})
            .reset_index(drop=True)
        )
        trend["std"] = 0.0
        return trend

    agg = (
        point_rows.groupby(["date", "lot_number"])["si_etch"]
        .agg(value="mean", std="std")
        .reset_index()
        .sort_values("date")
        .reset_index(drop=True)
    )
    agg["std"] = agg["std"].fillna(0.0)
    return agg
