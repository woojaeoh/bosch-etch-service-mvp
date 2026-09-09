from __future__ import annotations

import pandas as pd
import xgboost as xgb

from services.sensitivity_service import (
    get_feature_distribution,
    run_point_sensitivity_sweep,
    summarize_sensitivity,
)


def run_feature_sensitivity(
    model: xgb.XGBRegressor,
    point_feature_dataset: pd.DataFrame,
    feature_columns: list[str],
    feature_ranges: dict,
    date: str,
    point_id: str,
    target_feature: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict | None:
    """특정 date/point/feature에 대해 P05~P95 sensitivity sweep을 실행한다.

    wafer_number 미지정 시 Lot 내 첫 번째 wafer를 baseline으로 사용한다
    (sensitivity sweep은 단일 feature vector가 필요하므로 평균이 아닌 대표값을 쓴다).
    """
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
        used_wafer_number = wafer_number
    else:
        used_wafer_number = int(rows["wafer_number"].iloc[0])
        rows = rows[rows["wafer_number"] == used_wafer_number]

    baseline_row = rows.iloc[0]

    current_value = float(pd.to_numeric(baseline_row[target_feature], errors="coerce"))
    dist = get_feature_distribution(feature_ranges, target_feature, current_value)

    baseline_X = rows.iloc[[0]][feature_columns].apply(pd.to_numeric, errors="coerce")
    baseline_prediction = float(model.predict(baseline_X)[0])

    sweep_df = run_point_sensitivity_sweep(
        model,
        baseline_row,
        feature_columns,
        target_feature,
        sweep_min=dist["p05"],
        sweep_max=dist["p95"],
    )
    summary = summarize_sensitivity(sweep_df, current_value, baseline_prediction)

    return {
        "date": date,
        "point_id": point_id,
        "wafer_number_used": used_wafer_number,
        "target_feature": target_feature,
        "distribution": dist,
        "sweep": sweep_df,
        "summary": summary,
    }


def rank_features_by_sensitivity(
    model: xgb.XGBRegressor,
    point_feature_dataset: pd.DataFrame,
    feature_columns: list[str],
    feature_ranges: dict,
    date: str,
    point_id: str,
    candidate_features: list[str],
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> pd.DataFrame:
    """여러 후보 feature에 대해 sensitivity(P05~P95 prediction range)를 계산하고 정렬한다.

    "RF 관련 feature에 가장 민감한 point가 어디야?" 같은 질문에서
    후보 feature들의 민감도를 비교할 때 사용한다.
    """
    results = []
    for feat in candidate_features:
        result = run_feature_sensitivity(
            model,
            point_feature_dataset,
            feature_columns,
            feature_ranges,
            date,
            point_id,
            feat,
            lot_number=lot_number,
            wafer_number=wafer_number,
        )
        if result is None:
            continue
        results.append(
            {
                "feature": feat,
                "prediction_range": result["summary"]["prediction_range"],
                "p05_to_p95_delta": result["summary"]["p05_to_p95_delta"],
            }
        )

    return pd.DataFrame(results).sort_values("prediction_range", ascending=False).reset_index(
        drop=True
    )
