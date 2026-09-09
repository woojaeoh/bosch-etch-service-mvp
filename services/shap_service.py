from __future__ import annotations

import pandas as pd
import xgboost as xgb

SPATIAL_COLS = ["X", "Y", "radial_position"]
TOP_N_SHAP_DISPLAY = 10
TOP_N_SENSITIVITY_CANDIDATES = 5


def calculate_local_shap(
    model: xgb.XGBRegressor,
    sample_row: pd.DataFrame,
    feature_columns: list[str],
) -> pd.DataFrame:
    """단일 샘플(1행)의 local SHAP contribution을 계산한다.

    XGBoost native pred_contribs를 사용한다 (contrib 합 + bias == model.predict()와 일치).
    반환 컬럼: feature, feature_value, shap_value, abs_shap
    """
    X = sample_row[feature_columns].apply(pd.to_numeric, errors="coerce")
    booster = model.get_booster()
    dmatrix = xgb.DMatrix(X)
    contribs = booster.predict(dmatrix, pred_contribs=True)[0]

    shap_values = contribs[: len(feature_columns)]

    result = pd.DataFrame(
        {
            "feature": feature_columns,
            "feature_value": X.iloc[0].values,
            "shap_value": shap_values,
        }
    )
    result["abs_shap"] = result["shap_value"].abs()
    return result.sort_values("abs_shap", ascending=False).reset_index(drop=True)


def _with_direction_and_rank(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["direction"] = df["shap_value"].apply(
        lambda v: "prediction 증가" if v > 0 else "prediction 감소"
    )
    df["rank"] = range(1, len(df) + 1)
    return df[["rank", "feature", "feature_value", "shap_value", "direction"]]


def get_shap_display_table(
    shap_df: pd.DataFrame, n: int = TOP_N_SHAP_DISPLAY
) -> pd.DataFrame:
    """설명용 SHAP 표. 공간 feature(X/Y/radial_position)를 포함한 전체 Top-N."""
    return _with_direction_and_rank(shap_df.head(n))


def get_sensitivity_candidates(
    shap_df: pd.DataFrame, n: int = TOP_N_SENSITIVITY_CANDIDATES
) -> pd.DataFrame:
    """Sensitivity 조절 대상 후보. 공간 feature(위치 정보)는 제외한 Process Feature Top-N."""
    process_only = shap_df[~shap_df["feature"].isin(SPATIAL_COLS)]
    return _with_direction_and_rank(process_only.head(n))
