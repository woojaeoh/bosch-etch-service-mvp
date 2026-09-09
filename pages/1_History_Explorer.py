from __future__ import annotations

import streamlit as st

from components.history_charts import make_actual_wafer_map, make_point_trend_chart
from services.data_loader import load_date_lot_options, load_history_dataset
from services.history_service import (
    MAX_LOT_COMPARISON,
    filter_by_date_lot,
    get_common_wafer_numbers,
    get_global_color_range,
    get_point_trend,
)

st.set_page_config(layout="wide")

st.title("📜 History Explorer")
st.caption("실제 제조 이력에서 89-point Si Etch Depth(실측값)를 탐색합니다. 모델 예측이 아닙니다.")

try:
    dataset = load_history_dataset()
    date_lot_options = load_date_lot_options()
except Exception as exc:
    st.error(str(exc))
    st.stop()

st.markdown("### 필터")

option_labels = [
    f"{row.date} · Lot {row.lot_number}" for row in date_lot_options.itertuples()
]
label_to_pair = {
    label: (row.date, row.lot_number)
    for label, row in zip(option_labels, date_lot_options.itertuples())
}

selected_labels = st.multiselect(
    f"Date / Lot 선택 (최대 {MAX_LOT_COMPARISON}개)",
    options=option_labels,
)

if len(selected_labels) > MAX_LOT_COMPARISON:
    st.warning(f"최대 {MAX_LOT_COMPARISON}개까지만 선택할 수 있습니다. 처음 {MAX_LOT_COMPARISON}개만 사용합니다.")
    selected_labels = selected_labels[:MAX_LOT_COMPARISON]

if not selected_labels:
    st.info("Date / Lot을 1개 이상 선택하세요.")
    st.stop()

selected_pairs = [label_to_pair[label] for label in selected_labels]
filtered = filter_by_date_lot(dataset, selected_pairs)

common_wafers = get_common_wafer_numbers(filtered)
if not common_wafers:
    st.warning("선택한 Date/Lot 조합에 공통 Wafer 번호가 없습니다.")
    st.stop()

col_wafer, col_point = st.columns(2)
with col_wafer:
    wafer_number = st.selectbox("Wafer 선택", options=common_wafers)
with col_point:
    point_options = ["All Points"] + sorted(
        filtered["point_id"].dropna().unique(),
        key=lambda p: int(p.split()[-1]),
    )
    selected_point = st.selectbox("Point 선택", options=point_options)

wafer_filtered = filtered[filtered["wafer_number"] == wafer_number].copy()
color_range = get_global_color_range(wafer_filtered)

highlight_point_id = None if selected_point == "All Points" else selected_point

st.markdown("### Wafer Map — Actual Si Etch")

n_selected = len(selected_pairs)
map_cols = st.columns(2) if n_selected > 1 else st.columns(1)

for i, (date, lot_number) in enumerate(selected_pairs):
    subset = wafer_filtered[
        (wafer_filtered["date"] == date) & (wafer_filtered["lot_number"] == lot_number)
    ]
    if subset.empty:
        continue
    target_col = map_cols[i % len(map_cols)]
    with target_col:
        fig = make_actual_wafer_map(
            subset,
            color_range=color_range,
            title=f"{date} · Lot {lot_number} · Wafer {wafer_number}",
            highlight_point_id=highlight_point_id,
        )
        st.plotly_chart(fig, use_container_width=True)

st.markdown("### 실제값 Table")

table_df = wafer_filtered if selected_point == "All Points" else wafer_filtered[
    wafer_filtered["point_id"] == selected_point
]
display_cols = ["date", "lot_number", "wafer_number", "point_id", "X", "Y", "si_etch"]
table_df = table_df[display_cols].sort_values(
    ["date", "lot_number", "point_id"]
).rename(columns={"si_etch": "actual_si_etch"})

st.dataframe(table_df, use_container_width=True)
st.download_button(
    "CSV 다운로드",
    data=table_df.to_csv(index=False).encode("utf-8-sig"),
    file_name="history_explorer_actual_values.csv",
    mime="text/csv",
)

st.markdown("### Point Trend (날짜별 추세)")

if selected_point == "All Points":
    st.info("Point Trend를 보려면 위에서 특정 Point를 선택하세요.")
else:
    trend_mode = st.radio(
        "집계 방식",
        options=["특정 Wafer", "전체 Wafer 평균 ± 표준편차"],
        horizontal=True,
    )

    if trend_mode == "특정 Wafer":
        trend_df = get_point_trend(dataset, selected_point, wafer_number=wafer_number)
        mode_label = f"Wafer {wafer_number}"
    else:
        trend_df = get_point_trend(dataset, selected_point, wafer_number=None)
        mode_label = "All Wafers mean ± std"

    if trend_df.empty:
        st.info("해당 조건의 추세 데이터가 없습니다.")
    else:
        st.plotly_chart(
            make_point_trend_chart(trend_df, selected_point, mode_label),
            use_container_width=True,
        )
        st.dataframe(trend_df, use_container_width=True)
