from __future__ import annotations

import numpy as np
import pandas as pd
import xgboost as xgb

SWEEP_STEPS = 25


def get_feature_distribution(feature_ranges: dict, feature: str, current_value: float) -> dict:
    rng = feature_ranges[feature]
    return {
        "min": rng["min"],
        "p05": rng["p05"],
        "median": rng["median"],
        "p95": rng["p95"],
        "max": rng["max"],
        "current_value": current_value,
        "out_of_range": current_value < rng["p05"] or current_value > rng["p95"],
    }


def run_point_sensitivity_sweep(
    model: xgb.XGBRegressor,
    baseline_row: pd.Series,
    feature_columns: list[str],
    target_feature: str,
    sweep_min: float,
    sweep_max: float,
    n_steps: int = SWEEP_STEPS,
) -> pd.DataFrame:
    """선택 Feature만 P05~P95 구간에서 sweep하고 나머지는 baseline 값을 유지해 재예측한다."""
    sweep_values = np.linspace(sweep_min, sweep_max, n_steps)

    rows = []
    for val in sweep_values:
        row = baseline_row.copy()
        row[target_feature] = val
        rows.append(row)
    sweep_df = pd.DataFrame(rows)

    X = sweep_df[feature_columns].apply(pd.to_numeric, errors="coerce")
    predictions = model.predict(X)

    return pd.DataFrame(
        {
            "feature_value": sweep_values,
            "predicted_si_etch": predictions,
        }
    )


def summarize_sensitivity(
    sweep_df: pd.DataFrame,
    current_value: float,
    current_prediction: float,
) -> dict:
    p05_pred = sweep_df["predicted_si_etch"].iloc[0]
    p95_pred = sweep_df["predicted_si_etch"].iloc[-1]
    return {
        "current_feature_value": current_value,
        "current_prediction": current_prediction,
        "p05_prediction": p05_pred,
        "p95_prediction": p95_pred,
        "prediction_min": sweep_df["predicted_si_etch"].min(),
        "prediction_max": sweep_df["predicted_si_etch"].max(),
        "prediction_range": sweep_df["predicted_si_etch"].max()
        - sweep_df["predicted_si_etch"].min(),
        "p05_to_p95_delta": p95_pred - p05_pred,
    }


def run_wafer_sensitivity(
    model: xgb.XGBRegressor,
    wafer_points_df: pd.DataFrame,
    feature_columns: list[str],
    target_feature: str,
    simulated_value: float,
) -> pd.DataFrame:
    """동일 wafer의 89개 Point 전체에 대해 선택 Process Feature만 동일한 값으로 바꾸고
    X/Y/radial_position 등 나머지는 각 Point의 원래 값을 유지해 재예측한다.
    """
    baseline_X = wafer_points_df[feature_columns].apply(pd.to_numeric, errors="coerce")
    baseline_pred = model.predict(baseline_X)

    simulated_X = baseline_X.copy()
    simulated_X[target_feature] = simulated_value
    simulated_pred = model.predict(simulated_X)

    result = wafer_points_df[["point_id", "X", "Y"]].copy()
    result["baseline_prediction"] = baseline_pred
    result["simulated_prediction"] = simulated_pred
    result["delta"] = result["simulated_prediction"] - result["baseline_prediction"]
    return result
