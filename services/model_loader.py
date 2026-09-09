from __future__ import annotations

import json
from pathlib import Path

import streamlit as st
import xgboost as xgb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT_DIR = PROJECT_ROOT / "artifacts"
MODEL_PATH = ARTIFACT_DIR / "point_model_xgb.json"
FEATURE_PATH = ARTIFACT_DIR / "feature_columns.json"
META_PATH = ARTIFACT_DIR / "model_meta.json"
FEATURE_RANGES_PATH = ARTIFACT_DIR / "feature_ranges.json"


@st.cache_resource
def load_model():
    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"모델 파일이 없습니다: {MODEL_PATH}\n"
            "scripts/export_point_model.py를 먼저 실행하세요."
        )
    model = xgb.XGBRegressor()
    model.load_model(MODEL_PATH)
    return model


@st.cache_data
def load_feature_columns() -> list[str]:
    return json.loads(FEATURE_PATH.read_text(encoding="utf-8"))


@st.cache_data
def load_model_meta() -> dict:
    return json.loads(META_PATH.read_text(encoding="utf-8"))


@st.cache_data
def load_feature_ranges() -> dict:
    if not FEATURE_RANGES_PATH.exists():
        raise FileNotFoundError(
            f"Feature range 파일이 없습니다: {FEATURE_RANGES_PATH}\n"
            "scripts/export_point_model.py를 다시 실행하세요."
        )
    return json.loads(FEATURE_RANGES_PATH.read_text(encoding="utf-8"))
