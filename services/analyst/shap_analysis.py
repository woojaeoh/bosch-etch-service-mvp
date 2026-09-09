from __future__ import annotations

import pandas as pd
import xgboost as xgb

from services.shap_service import calculate_local_shap as _calculate_local_shap


def get_point_shap(
    model: xgb.XGBRegressor,
    point_feature_dataset: pd.DataFrame,
    feature_columns: list[str],
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> pd.DataFrame | None:
    """특정 date/point의 local SHAP을 계산한다.

    wafer_number가 지정되면 해당 wafer 1개 기준.
    지정되지 않으면 Lot 내 모든 wafer 각각의 SHAP을 계산한 뒤 feature별 평균을 반환한다
    (평균 feature vector가 아니라, 평균 SHAP contribution).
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
        return _calculate_local_shap(model, rows.iloc[[0]], feature_columns)

    per_wafer_shap = []
    for _, wafer_row in rows.iterrows():
        single_row_df = pd.DataFrame([wafer_row])
        shap_df = _calculate_local_shap(model, single_row_df, feature_columns)
        per_wafer_shap.append(shap_df.set_index("feature")[["feature_value", "shap_value"]])

    if not per_wafer_shap:
        return None

    combined = pd.concat(per_wafer_shap)
    averaged = combined.groupby("feature").mean().reset_index()
    averaged["abs_shap"] = averaged["shap_value"].abs()
    return averaged.sort_values("abs_shap", ascending=False).reset_index(drop=True)


def compare_shap_contributions(
    current_shap: pd.DataFrame,
    previous_shap: pd.DataFrame,
) -> pd.DataFrame:
    """두 시점의 SHAP contribution을 feature 단위로 비교한다.

    반환 컬럼: feature, previous_shap, current_shap, shap_delta
    """
    curr = current_shap.set_index("feature")["shap_value"].rename("current_shap")
    prev = previous_shap.set_index("feature")["shap_value"].rename("previous_shap")
    merged = pd.concat([prev, curr], axis=1).reset_index()
    merged["shap_delta"] = merged["current_shap"] - merged["previous_shap"]
    return merged.sort_values("shap_delta", key=lambda s: s.abs(), ascending=False)


def rank_contributing_features(
    feature_comparison: pd.DataFrame,
    shap_comparison: pd.DataFrame,
    top_n: int = 5,
) -> pd.DataFrame:
    """Feature 변화량 + SHAP contribution 변화를 결합해 기여 Feature를 랭킹한다.

    랭킹 기준(계획서 6.4):
    1. Current local |SHAP|
    2. Previous 대비 Feature 변화량
    3. Previous 대비 SHAP contribution 변화
    """
    merged = feature_comparison.merge(shap_comparison, on="feature", how="inner")
    merged["current_abs_shap"] = merged["current_shap"].abs()
    merged["feature_abs_delta"] = merged["delta"].abs()
    merged["shap_abs_delta"] = merged["shap_delta"].abs()

    merged["_rank_score"] = (
        merged["current_abs_shap"].rank(ascending=False)
        + merged["feature_abs_delta"].rank(ascending=False)
        + merged["shap_abs_delta"].rank(ascending=False)
    )
    ranked = merged.sort_values("_rank_score").head(top_n).reset_index(drop=True)
    ranked["rank"] = range(1, len(ranked) + 1)

    return ranked[
        [
            "rank",
            "feature",
            "previous_value",
            "current_value",
            "delta",
            "previous_shap",
            "current_shap",
            "shap_delta",
        ]
    ]
