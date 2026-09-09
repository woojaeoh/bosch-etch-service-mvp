from __future__ import annotations

import pandas as pd
import streamlit as st

from components.sensitivity_charts import (
    make_sensitivity_curve,
    make_wafer_difference_map,
    make_wafer_prediction_map,
)
from services.data_loader import load_date_lot_options, load_point_feature_dataset
from services.model_loader import (
    load_feature_columns,
    load_feature_ranges,
    load_model,
)
from services.sensitivity_service import (
    get_feature_distribution,
    run_point_sensitivity_sweep,
    run_wafer_sensitivity,
    summarize_sensitivity,
)
from services.shap_service import (
    calculate_local_shap,
    get_sensitivity_candidates,
    get_shap_display_table,
)

st.set_page_config(layout="wide")

st.title("🎯 Feature Sensitivity Explorer")
st.caption(
    "특정 Point의 예측에 어떤 Feature가 중요하게 작용했는지, "
    "그 Feature가 실제 관측 범위 안에서 변화할 때 모델 예측이 얼마나 민감하게 반응하는지 보여줍니다."
)
st.info(
    "이 기능은 What-if / Sensitivity 분석이며 Recipe 추천이나 인과관계 증명이 아닙니다.\n\n"
    "SHAP과 sensitivity 분석은 모델의 예측 기여도를 설명하며 물리적 인과관계를 직접 증명하지 않습니다."
)

try:
    model = load_model()
    feature_columns = load_feature_columns()
    feature_ranges = load_feature_ranges()
    point_dataset = load_point_feature_dataset()
    date_lot_options = load_date_lot_options()
except Exception as exc:
    st.error(str(exc))
    st.stop()

st.markdown("### Baseline Sample 선택")

option_labels = [f"{row.date} · Lot {row.lot_number}" for row in date_lot_options.itertuples()]
label_to_pair = {
    label: (row.date, row.lot_number)
    for label, row in zip(option_labels, date_lot_options.itertuples())
}

c1, c2, c3 = st.columns(3)
with c1:
    selected_label = st.selectbox("Date / Lot", options=option_labels)
selected_date, selected_lot = label_to_pair[selected_label]

lot_points = point_dataset[
    (point_dataset["date"] == selected_date) & (point_dataset["lot_number"] == selected_lot)
]

with c2:
    wafer_number = st.selectbox("Wafer", options=sorted(lot_points["wafer_number"].unique()))

wafer_points = lot_points[lot_points["wafer_number"] == wafer_number].copy()

with c3:
    point_id = st.selectbox(
        "Point",
        options=sorted(wafer_points["point_id"].unique(), key=lambda p: int(p.split()[-1])),
    )

baseline_rows = wafer_points[wafer_points["point_id"] == point_id]
if baseline_rows.empty:
    st.warning("선택한 조합에 해당하는 Point 데이터가 없습니다.")
    st.stop()

baseline_row = baseline_rows.iloc[0]
baseline_df = baseline_rows.iloc[[0]]

baseline_X = baseline_df[feature_columns].apply(pd.to_numeric, errors="coerce")
baseline_prediction = float(model.predict(baseline_X)[0])
actual_value = float(baseline_row["si_etch"])
error = baseline_prediction - actual_value

st.markdown("### Baseline 정보")
m1, m2, m3 = st.columns(3)
m1.metric("Actual Etch Depth", f"{actual_value:.4f}")
m2.metric("Model Prediction", f"{baseline_prediction:.4f}")
m3.metric("Prediction Error", f"{error:+.4f}")

st.markdown("### SHAP Top 10 — 현재 Point 예측 기여도")
shap_df = calculate_local_shap(model, baseline_df, feature_columns)
shap_display = get_shap_display_table(shap_df)
st.caption("공간 Feature(X, Y, radial_position)도 실제로 중요했다면 그대로 포함해 보여줍니다.")
st.dataframe(
    shap_display.style.format(
        {"feature_value": "{:.4f}", "shap_value": "{:+.4f}"}
    ),
    use_container_width=True,
    hide_index=True,
)

st.markdown("### Sensitivity 대상 Process Feature 선택")
st.caption(
    "X, Y, radial_position은 공정 조건이 아니라 Wafer 위치 정보이므로 "
    "Sensitivity 조절 대상에서 제외합니다."
)

candidates = get_sensitivity_candidates(shap_df)
if candidates.empty:
    st.warning("Sensitivity 후보로 사용할 Process Feature가 없습니다.")
    st.stop()

candidate_options = candidates["feature"].tolist()
target_feature = st.radio(
    "1개 Feature 선택",
    options=candidate_options,
    format_func=lambda f: f"{f}  (SHAP {candidates.set_index('feature').loc[f, 'shap_value']:+.4f})",
)

current_value = float(pd.to_numeric(baseline_row[target_feature], errors="coerce"))
dist = get_feature_distribution(feature_ranges, target_feature, current_value)

st.markdown("### Feature 실제 관측 범위")
d1, d2, d3, d4, d5 = st.columns(5)
d1.metric("Min", f"{dist['min']:.4f}")
d2.metric("P05", f"{dist['p05']:.4f}")
d3.metric("Median", f"{dist['median']:.4f}")
d4.metric("P95", f"{dist['p95']:.4f}")
d5.metric("Max", f"{dist['max']:.4f}")

if dist["out_of_range"]:
    st.warning(
        f"현재 값({current_value:.4f})이 학습 데이터의 P05~P95 범위를 벗어납니다."
    )

st.caption(
    "engineered feature는 실제 recipe setpoint와 동일하지 않을 수 있습니다 "
    "(예: 통계적으로 가공된 mean/std/slope 형태의 feature)."
)

sweep_df = run_point_sensitivity_sweep(
    model,
    baseline_row,
    feature_columns,
    target_feature,
    sweep_min=dist["p05"],
    sweep_max=dist["p95"],
)

st.markdown("### Point Sensitivity Curve")
st.plotly_chart(
    make_sensitivity_curve(sweep_df, current_value, baseline_prediction, target_feature),
    use_container_width=True,
)

summary = summarize_sensitivity(sweep_df, current_value, baseline_prediction)
s1, s2, s3, s4 = st.columns(4)
s1.metric("Current Prediction", f"{summary['current_prediction']:.4f}")
s2.metric("P05 Prediction", f"{summary['p05_prediction']:.4f}")
s3.metric("P95 Prediction", f"{summary['p95_prediction']:.4f}")
s4.metric("P05→P95 변화량", f"{summary['p05_to_p95_delta']:+.4f}")
st.caption("XGBoost는 piecewise 예측이므로 위 결과를 단순 선형 기울기로 과도하게 해석하지 않습니다.")

st.markdown("### Sensitivity 결과 Table")
sweep_display = sweep_df.copy()
sweep_display["delta_vs_current"] = sweep_display["predicted_si_etch"] - baseline_prediction
st.dataframe(
    sweep_display.rename(
        columns={
            "feature_value": target_feature,
            "predicted_si_etch": "Predicted Etch Depth",
            "delta_vs_current": "Delta vs Current",
        }
    ),
    use_container_width=True,
)
st.download_button(
    "Sensitivity 결과 CSV 다운로드",
    data=sweep_display.to_csv(index=False).encode("utf-8-sig"),
    file_name=f"sensitivity_{target_feature}_{point_id}.csv",
    mime="text/csv",
)

st.divider()
st.markdown("### Wafer 전체 영향 보기 (보조 기능)")
st.caption(
    "선택 Feature 변화가 같은 Wafer의 89개 Point 예측 분포에 어떻게 나타나는지 확인합니다. "
    "메인 기능이 아니라 보조 참고 기능입니다."
)

if "run_wafer_sim" not in st.session_state:
    st.session_state["run_wafer_sim"] = False

if st.button("🔍 Wafer 전체 영향 보기"):
    st.session_state["run_wafer_sim"] = True

if st.session_state["run_wafer_sim"]:
    simulated_value = st.slider(
        f"Simulation Value ({target_feature})",
        min_value=float(dist["p05"]),
        max_value=float(dist["p95"]),
        value=float(current_value),
    )

    wafer_result = run_wafer_sensitivity(
        model, wafer_points, feature_columns, target_feature, simulated_value
    )

    st.warning(
        "본 시뮬레이션은 하나의 입력 Feature만 변경했을 때 학습된 모델 prediction이 "
        "어떻게 변하는지 보여주는 민감도 분석입니다.\n\n"
        "실제 공정에서 해당 Feature를 독립적으로 제어할 수 있다는 의미가 아니며, "
        "실제 Etch Depth 변화의 물리적 인과관계를 증명하지 않습니다."
    )

    map_c1, map_c2 = st.columns(2)
    with map_c1:
        st.plotly_chart(
            make_wafer_prediction_map(
                wafer_result, "baseline_prediction", "Baseline Prediction Map"
            ),
            use_container_width=True,
        )
    with map_c2:
        st.plotly_chart(
            make_wafer_prediction_map(
                wafer_result, "simulated_prediction", "Simulated Prediction Map"
            ),
            use_container_width=True,
        )

    st.plotly_chart(make_wafer_difference_map(wafer_result), use_container_width=True)

    st.dataframe(
        wafer_result.rename(
            columns={
                "baseline_prediction": "Baseline Prediction",
                "simulated_prediction": "Simulated Prediction",
                "delta": "Delta",
            }
        ),
        use_container_width=True,
    )
    st.download_button(
        "Wafer 영향 결과 CSV 다운로드",
        data=wafer_result.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"wafer_sensitivity_{target_feature}_{selected_date}_lot{selected_lot}_wafer{wafer_number}.csv",
        mime="text/csv",
    )
