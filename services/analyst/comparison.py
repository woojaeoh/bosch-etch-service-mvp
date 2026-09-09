from __future__ import annotations

import pandas as pd


def compare_actual_values(current: dict, previous: dict) -> dict:
    """history_query.get_actual_value() 결과 두 개를 비교한다."""
    if current["value"] is None or previous["value"] is None:
        return {
            "current": current,
            "previous": previous,
            "delta": None,
            "percent_delta": None,
        }
    delta = current["value"] - previous["value"]
    percent_delta = (delta / previous["value"] * 100) if previous["value"] else None
    return {
        "current": current,
        "previous": previous,
        "delta": delta,
        "percent_delta": percent_delta,
    }


def _resolve_feature_row(
    point_feature_dataset: pd.DataFrame,
    date: str,
    point_id: str,
    lot_number: int | None,
    wafer_number: int | None,
    feature_columns: list[str],
) -> pd.Series | None:
    rows = point_feature_dataset[
        (point_feature_dataset["date"] == date)
        & (point_feature_dataset["point_id"] == point_id)
    ]
    if lot_number is not None:
        rows = rows[rows["lot_number"] == lot_number]
    if rows.empty:
        return None

    if wafer_number is not None:
        rows = rows[rows["wafer_number"] == wafer_number]
        if rows.empty:
            return None
        return rows.iloc[0]

    # wafer 미지정: 각 feature를 Lot 내 wafer 평균으로 합성한 가상 row
    mean_row = rows[feature_columns].apply(pd.to_numeric, errors="coerce").mean()
    mean_row["date"] = date
    mean_row["point_id"] = point_id
    mean_row["lot_number"] = rows["lot_number"].iloc[0]
    return mean_row


def compare_feature_values(
    point_feature_dataset: pd.DataFrame,
    feature_columns: list[str],
    current_date: str,
    previous_date: str,
    point_id: str,
    lot_number: int | None = None,
    current_wafer: int | None = None,
    previous_wafer: int | None = None,
) -> pd.DataFrame:
    """두 시점(date) 사이 동일 Point의 feature 값 변화량을 계산한다.

    반환 컬럼: feature, previous_value, current_value, delta, percent_delta
    """
    current_row = _resolve_feature_row(
        point_feature_dataset, current_date, point_id, lot_number, current_wafer, feature_columns
    )
    previous_row = _resolve_feature_row(
        point_feature_dataset, previous_date, point_id, lot_number, previous_wafer, feature_columns
    )

    if current_row is None or previous_row is None:
        return pd.DataFrame(
            columns=["feature", "previous_value", "current_value", "delta", "percent_delta"]
        )

    rows = []
    for feat in feature_columns:
        prev_val = float(pd.to_numeric(previous_row[feat], errors="coerce"))
        curr_val = float(pd.to_numeric(current_row[feat], errors="coerce"))
        delta = curr_val - prev_val
        percent_delta = (delta / prev_val * 100) if prev_val else None
        rows.append(
            {
                "feature": feat,
                "previous_value": prev_val,
                "current_value": curr_val,
                "delta": delta,
                "percent_delta": percent_delta,
            }
        )
    return pd.DataFrame(rows)


def compare_lot_regions(
    dataset: pd.DataFrame,
    date_a: str,
    lot_a: int,
    date_b: str,
    lot_b: int,
    region: str = "edge",
    edge_radius_threshold: float | None = None,
) -> dict:
    """두 Lot의 특정 영역(edge/center) 평균 si_etch 차이를 비교한다.

    region 판별은 radial_position(sqrt(X^2+Y^2)) 기준이며,
    edge_radius_threshold 미지정 시 전체 데이터의 75th percentile을 경계로 사용한다.
    """
    import numpy as np

    working = dataset.copy()
    working["radial_position"] = np.sqrt(
        working["X"].astype(float) ** 2 + working["Y"].astype(float) ** 2
    )

    if edge_radius_threshold is None:
        edge_radius_threshold = float(working["radial_position"].quantile(0.75))

    if region == "edge":
        mask = working["radial_position"] >= edge_radius_threshold
    else:
        mask = working["radial_position"] < edge_radius_threshold

    region_df = working[mask]

    a_df = region_df[(region_df["date"] == date_a) & (region_df["lot_number"] == lot_a)]
    b_df = region_df[(region_df["date"] == date_b) & (region_df["lot_number"] == lot_b)]

    a_mean = float(a_df["si_etch"].mean()) if not a_df.empty else None
    b_mean = float(b_df["si_etch"].mean()) if not b_df.empty else None
    delta = (b_mean - a_mean) if (a_mean is not None and b_mean is not None) else None

    return {
        "region": region,
        "edge_radius_threshold": edge_radius_threshold,
        "lot_a": {"date": date_a, "lot_number": lot_a, "mean": a_mean, "n_points": len(a_df)},
        "lot_b": {"date": date_b, "lot_number": lot_b, "mean": b_mean, "n_points": len(b_df)},
        "delta": delta,
    }
