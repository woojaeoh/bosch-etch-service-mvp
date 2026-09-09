from __future__ import annotations

from functools import lru_cache

from services.analyst.dispatcher import AnalysisContext
from services.data_loader import (
    load_available_dates,
    load_history_dataset,
    load_point_feature_dataset,
)
from services.model_loader import load_feature_columns, load_feature_ranges, load_model


@lru_cache(maxsize=1)
def get_analysis_context() -> AnalysisContext:
    """agent/tools.py의 Tool들이 공유하는 모델/데이터셋 묶음.

    services/*.py의 @st.cache_data/@st.cache_resource 로더를 그대로 재사용한다
    (Streamlit 런타임 밖에서도 동작 - 캐시 데코레이터는 no-op으로 폴백).
    프로세스당 한 번만 로드하도록 lru_cache로 감싼다.
    """
    return AnalysisContext(
        model=load_model(),
        history_dataset=load_history_dataset(),
        point_feature_dataset=load_point_feature_dataset(),
        feature_columns=load_feature_columns(),
        feature_ranges=load_feature_ranges(),
        available_dates=load_available_dates(),
    )
