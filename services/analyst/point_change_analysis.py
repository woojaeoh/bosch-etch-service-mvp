from __future__ import annotations

import pandas as pd
import xgboost as xgb

from services.analyst.comparison import compare_actual_values, compare_feature_values
from services.analyst.history_query import get_actual_value, get_previous_available_date
from services.analyst.sensitivity_analysis import run_feature_sensitivity
from services.analyst.shap_analysis import (
    compare_shap_contributions,
    get_point_shap,
    rank_contributing_features,
)

TOP_N_CONTRIBUTING_FEATURES = 5


def analyze_point_change(
    model: xgb.XGBRegressor,
    history_dataset: pd.DataFrame,
    point_feature_dataset: pd.DataFrame,
    feature_columns: list[str],
    feature_ranges: dict,
    available_dates: list[str],
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
    run_sensitivity_for_top: int = 1,
) -> dict | None:
    """CAUSE_EXPLAIN intent의 본체.

    "7월 23일 Point 3 Etch Depth가 왜 올랐어?" 같은 질문에 대해
    실제값 변화 -> feature 변화 -> SHAP 비교 -> 기여 feature 랭킹 -> (선택) sensitivity
    를 순서대로 계산해 하나의 결과로 묶는다.
    """
    previous_date = get_previous_available_date(available_dates, date)
    if previous_date is None:
        return {
            "error": f"{date}보다 이전에 비교 가능한 날짜가 없습니다.",
            "date": date,
            "point_id": point_id,
        }

    current_actual = get_actual_value(history_dataset, date, point_id, lot_number, wafer_number)
    previous_actual = get_actual_value(
        history_dataset, previous_date, point_id, lot_number, wafer_number
    )
    actual_comparison = compare_actual_values(current_actual, previous_actual)

    feature_comparison = compare_feature_values(
        point_feature_dataset,
        feature_columns,
        current_date=date,
        previous_date=previous_date,
        point_id=point_id,
        lot_number=lot_number,
        current_wafer=wafer_number,
        previous_wafer=wafer_number,
    )

    current_shap = get_point_shap(
        model, point_feature_dataset, feature_columns, date, point_id, lot_number, wafer_number
    )
    previous_shap = get_point_shap(
        model,
        point_feature_dataset,
        feature_columns,
        previous_date,
        point_id,
        lot_number,
        wafer_number,
    )

    if current_shap is None or previous_shap is None or feature_comparison.empty:
        return {
            "error": "SHAP 또는 feature 비교에 필요한 데이터를 찾지 못했습니다.",
            "actual_comparison": actual_comparison,
            "date": date,
            "previous_date": previous_date,
            "point_id": point_id,
        }

    shap_comparison = compare_shap_contributions(current_shap, previous_shap)
    top_features = rank_contributing_features(
        feature_comparison, shap_comparison, top_n=TOP_N_CONTRIBUTING_FEATURES
    )

    sensitivity_results = []
    for feat in top_features["feature"].head(run_sensitivity_for_top):
        sens = run_feature_sensitivity(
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
        if sens is not None:
            sensitivity_results.append(sens)

    return {
        "date": date,
        "previous_date": previous_date,
        "point_id": point_id,
        "lot_number": lot_number,
        "wafer_number": wafer_number,
        "actual_comparison": actual_comparison,
        "top_contributing_features": top_features,
        "sensitivity_results": sensitivity_results,
    }
