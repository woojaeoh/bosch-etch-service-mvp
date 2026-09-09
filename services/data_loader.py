from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from services.model_loader import load_feature_columns

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
ARTIFACT_DIR = PROJECT_ROOT / "artifacts"

WAFER_FEATURE_PATH = DATA_DIR / "wafer_feature_table.csv"
POINT_MEASUREMENT_PATH = DATA_DIR / "Si_Oxide_etch_89_points.csv"
POINT_COORDINATE_MAP_PATH = ARTIFACT_DIR / "point_coordinate_map.csv"


def _build_point_coordinate_map(point_df: pd.DataFrame) -> pd.DataFrame:
    """89개 (X, Y) 좌표에 결정론적인 point_id를 부여한다.

    모든 wafer가 동일한 (X, Y) 그리드를 공유한다는 전제 하에,
    Y 내림차순 -> X 오름차순 정렬 순서로 Point 01..89를 고정 배정한다.
    한 번 생성되면 artifacts/point_coordinate_map.csv에 저장해 재실행 시에도 동일하게 유지한다.
    """
    grid = point_df[["X", "Y"]].drop_duplicates().sort_values(
        ["Y", "X"], ascending=[False, True]
    ).reset_index(drop=True)
    grid["point_id"] = [f"Point {i + 1:02d}" for i in range(len(grid))]
    return grid[["point_id", "X", "Y"]]


@st.cache_data
def load_point_coordinate_map() -> pd.DataFrame:
    if POINT_COORDINATE_MAP_PATH.exists():
        return pd.read_csv(POINT_COORDINATE_MAP_PATH)

    point_df = pd.read_csv(POINT_MEASUREMENT_PATH)
    coord_map = _build_point_coordinate_map(point_df)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    coord_map.to_csv(POINT_COORDINATE_MAP_PATH, index=False)
    return coord_map


@st.cache_data
def load_wafer_feature_table() -> pd.DataFrame:
    if not WAFER_FEATURE_PATH.exists():
        raise FileNotFoundError(f"Wafer feature 파일이 없습니다: {WAFER_FEATURE_PATH}")
    return pd.read_csv(WAFER_FEATURE_PATH)


@st.cache_data
def load_point_measurements() -> pd.DataFrame:
    if not POINT_MEASUREMENT_PATH.exists():
        raise FileNotFoundError(f"Point 측정 파일이 없습니다: {POINT_MEASUREMENT_PATH}")
    return pd.read_csv(POINT_MEASUREMENT_PATH)


@st.cache_data
def load_history_dataset() -> pd.DataFrame:
    """History Explorer가 쓰는 표준 통합 데이터셋.

    표준 컬럼: date, lot_number, wafer_number, point_id, X, Y, si_etch
    si_etch는 실측값이며 모델 예측이 아니다.
    """
    wafer_df = load_wafer_feature_table()
    point_df = load_point_measurements()
    coord_map = load_point_coordinate_map()

    date_lookup = wafer_df[["lot_number", "wafer_order", "date_key"]].rename(
        columns={"wafer_order": "wafer_number", "date_key": "date"}
    )

    merged = point_df.merge(
        date_lookup,
        on=["lot_number", "wafer_number"],
        how="left",
        validate="many_to_one",
    )
    merged = merged.merge(coord_map, on=["X", "Y"], how="left")

    missing_date = merged["date"].isna().sum()
    if missing_date:
        raise ValueError(
            f"{missing_date}개 point row에 대해 date 매핑을 찾지 못했습니다. "
            "wafer_feature_table.csv의 lot_number/wafer_order를 확인하세요."
        )

    return merged[
        ["date", "lot_number", "wafer_number", "point_id", "X", "Y", "si_etch"]
    ].copy()


@st.cache_data
def load_available_dates() -> list[str]:
    dataset = load_history_dataset()
    return sorted(dataset[["date", "lot_number"]].drop_duplicates()["date"].unique())


@st.cache_data
def load_date_lot_options() -> pd.DataFrame:
    """UI 선택지용: date <-> lot_number 매핑 테이블 (날짜순 정렬)."""
    dataset = load_history_dataset()
    options = dataset[["date", "lot_number"]].drop_duplicates()
    return options.sort_values("date").reset_index(drop=True)


@st.cache_data
def load_point_feature_dataset() -> pd.DataFrame:
    """Feature Sensitivity Explorer가 쓰는 point-level feature 데이터셋.

    scripts/export_point_model.py의 build_point_dataset과 동일한 merge 규칙을 따른다
    (lot_number/wafer_number <-> lot_number/wafer_order, X/Y로 radial_position 계산).
    표준 식별 컬럼(date, lot_number, wafer_number, point_id, X, Y, si_etch) +
    모델이 사용하는 feature_columns(20개)를 포함한다.
    """
    wafer_df = load_wafer_feature_table()
    point_df = load_point_measurements()
    coord_map = load_point_coordinate_map()
    feature_columns = load_feature_columns()

    point_df = point_df.copy()
    point_df["radial_position"] = np.sqrt(
        point_df["X"].astype(float) ** 2 + point_df["Y"].astype(float) ** 2
    )

    wafer_feature_cols = [
        c for c in feature_columns if c in wafer_df.columns and c != "wafer_order"
    ]

    merged = point_df.merge(
        wafer_df[["lot_number", "wafer_order", "date_key"] + wafer_feature_cols],
        left_on=["lot_number", "wafer_number"],
        right_on=["lot_number", "wafer_order"],
        how="inner",
        validate="many_to_one",
    )
    merged = merged.merge(coord_map, on=["X", "Y"], how="left")
    merged = merged.rename(columns={"date_key": "date"})

    missing = [c for c in feature_columns if c not in merged.columns]
    if missing:
        raise ValueError(f"Point feature 데이터셋에 누락된 feature: {missing}")

    id_cols = ["date", "lot_number", "wafer_number", "point_id", "X", "Y", "si_etch"]
    extra_feature_cols = [c for c in feature_columns if c not in id_cols]
    return merged[id_cols + extra_feature_cols].copy()
