"""
07/08 최종 노트북의 서비스용 Point-level 모델 artifact 생성 스크립트.

사용 예:
python scripts/export_point_model.py \
  --wafer-features ~/BOSCH_DATASET/outputs/06_feature_engineering/wafer_feature_table.csv \
  --point-target ~/BOSCH_DATASET/Si_Oxide_etch_89_points.csv

주의:
- 이 스크립트는 LOLO 평가를 다시 하는 용도가 아닙니다.
- 노트북에서 최종 선택된 20개 feature와 XGBoost 설정을 사용해
  사용 가능한 전체 학습 데이터에 최종 deployment model을 fit하고 저장합니다.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_DIR = PROJECT_ROOT / "artifacts"
FEATURE_PATH = ARTIFACT_DIR / "feature_columns.json"
FEATURE_RANGES_PATH = ARTIFACT_DIR / "feature_ranges.json"

# What-if 시뮬레이션에서 슬라이더로 조절하면 안 되는 공간/식별 feature.
# (웨이퍼 위치를 바꾸는 것이지 공정 조건을 바꾸는 게 아니므로 별도 UI로 다룬다)
SPATIAL_COLS = ["X", "Y", "radial_position"]

EXCLUDE_COLS = [
    "wafer_key",
    "date_key",
    "lot_number",
    "n_cycles_detected",
    "cycle_count_mismatch",
    "shutdown_gap_is_anomalous",
    "conditioning_material",
    "conditioning_count",
    "etch_depth_mean",
]

XGB_PARAMS_POINT = dict(
    n_estimators=400,
    max_depth=4,
    learning_rate=0.05,
    subsample=0.8,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    random_state=42,
    objective="reg:squarederror",
    n_jobs=-1,
)


def build_point_dataset(
    wafer_feature_df: pd.DataFrame,
    point_target_df: pd.DataFrame,
) -> pd.DataFrame:
    wafer_feature_cols = [
        c for c in wafer_feature_df.columns if c not in EXCLUDE_COLS
    ]

    target = point_target_df.copy()
    required_target = {"lot_number", "wafer_number", "X", "Y", "si_etch"}
    missing = required_target - set(target.columns)
    if missing:
        raise ValueError(f"Point target 필수 컬럼 누락: {sorted(missing)}")

    target["radial_position"] = np.sqrt(
        target["X"].astype(float) ** 2 + target["Y"].astype(float) ** 2
    )

    merged = target.merge(
        wafer_feature_df[["lot_number"] + wafer_feature_cols],
        left_on=["lot_number", "wafer_number"],
        right_on=["lot_number", "wafer_order"],
        how="inner",
        validate="many_to_one",
    )
    return merged


def build_feature_ranges(
    model_df: pd.DataFrame,
    feature_columns: list[str],
) -> dict:
    ranges = {}
    for col in feature_columns:
        series = pd.to_numeric(model_df[col], errors="coerce").dropna()
        ranges[col] = {
            "is_spatial": col in SPATIAL_COLS,
            "min": float(series.min()),
            "p05": float(series.quantile(0.05)),
            "median": float(series.median()),
            "p95": float(series.quantile(0.95)),
            "max": float(series.max()),
        }
    return ranges


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wafer-features", required=True)
    parser.add_argument("--point-target", required=True)
    args = parser.parse_args()

    wafer_feature_df = pd.read_csv(Path(args.wafer_features).expanduser())
    point_target_df = pd.read_csv(Path(args.point_target).expanduser())
    model_df = build_point_dataset(wafer_feature_df, point_target_df)

    feature_columns = json.loads(FEATURE_PATH.read_text(encoding="utf-8"))
    missing = [c for c in feature_columns if c not in model_df.columns]
    if missing:
        raise ValueError(
            "최종 모델 feature를 데이터에서 찾을 수 없습니다:\n- "
            + "\n- ".join(missing)
        )

    X = model_df[feature_columns]
    y = model_df["si_etch"]

    model = xgb.XGBRegressor(**XGB_PARAMS_POINT)
    model.fit(X, y)

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    model_path = ARTIFACT_DIR / "point_model_xgb.json"
    model.save_model(model_path)

    feature_ranges = build_feature_ranges(model_df, feature_columns)
    FEATURE_RANGES_PATH.write_text(
        json.dumps(feature_ranges, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    training_meta = {
        "n_rows": int(len(model_df)),
        "n_wafers": int(
            model_df.groupby(["lot_number", "wafer_number"]).ngroups
        ),
        "n_features": len(feature_columns),
        "target": "si_etch",
        "model_path": str(model_path),
    }
    (ARTIFACT_DIR / "deployment_training_meta.json").write_text(
        json.dumps(training_meta, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("서비스용 모델 저장 완료")
    print(json.dumps(training_meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
