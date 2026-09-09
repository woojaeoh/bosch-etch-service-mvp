from __future__ import annotations

import streamlit as st

from services.data_loader import (
    load_available_dates,
    load_history_dataset,
    load_point_feature_dataset,
)
from services.model_loader import load_feature_columns, load_feature_ranges, load_model
from services.analyst.dispatcher import AnalysisContext, route_question
from services.analyst.intent_router import Intent
from services.analyst.result_formatter import format_analysis_result
from rag.assistant import generate_response
from rag.retrieval import retrieve

st.set_page_config(layout="wide")

st.title("🧠 AI Process Analyst")
st.caption(
    "실제 측정 데이터, SHAP 기여도, Feature Sensitivity 분석 결과를 바탕으로 질문에 답합니다. "
    "필요할 때만 공정/모델링 문서를 참고합니다."
)

EXAMPLE_QUESTIONS = [
    "7월 9일 Point 3 값 얼마야?",
    "7월 9일 Point 3이 왜 올랐어?",
    "Point 3은 Heater2Temp에 얼마나 민감해?",
    "LOLO를 왜 사용했어?",
]

try:
    model = load_model()
    feature_columns = load_feature_columns()
    feature_ranges = load_feature_ranges()
    history_dataset = load_history_dataset()
    point_feature_dataset = load_point_feature_dataset()
    available_dates = load_available_dates()
except Exception as exc:
    st.error(str(exc))
    st.stop()

ctx = AnalysisContext(
    model=model,
    history_dataset=history_dataset,
    point_feature_dataset=point_feature_dataset,
    feature_columns=feature_columns,
    feature_ranges=feature_ranges,
    available_dates=available_dates,
)

if "analyst_question" not in st.session_state:
    st.session_state["analyst_question"] = ""

st.markdown("##### 예시 질문")
example_cols = st.columns(len(EXAMPLE_QUESTIONS))
for col, q in zip(example_cols, EXAMPLE_QUESTIONS):
    if col.button(q, use_container_width=True):
        st.session_state["analyst_question"] = q

with st.form("analyst_form"):
    question = st.text_input(
        "질문을 입력하세요",
        value=st.session_state["analyst_question"],
        placeholder="예: 7월 9일 Point 3이 왜 올랐어?",
    )
    submitted = st.form_submit_button("질문하기", type="primary")

if not submitted or not question.strip():
    st.info("질문을 입력하거나 위 예시 질문 버튼을 눌러주세요.")
    st.stop()

st.session_state["analyst_question"] = question

with st.spinner("분석 중..."):
    result = route_question(question, ctx)

    rag_chunks = []
    if result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED):
        rag_chunks = retrieve(question)

    answer = generate_response(question, result, rag_chunks=rag_chunks)

st.markdown("### AI 답변")
st.markdown(answer)

if result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED) and rag_chunks:
    st.markdown("###### 근거 문서")
    for source in sorted({c["source"] for c in rag_chunks}):
        st.caption(f"- {source}")

with st.expander("🔍 분석 상세 보기"):
    st.markdown("**Intent**")
    st.code(result.intent.value)

    st.markdown("**Parsed Entities**")
    st.json(
        {
            "date": result.entities.date,
            "lot_number": result.entities.lot_number,
            "wafer_number": result.entities.wafer_number,
            "point_id": result.entities.point_id,
            "features": result.entities.features,
        }
    )

    if result.error:
        st.markdown("**Error**")
        st.warning(result.error)

    if result.data:
        st.markdown("**구조화 분석 결과 (원문)**")
        st.text(format_analysis_result(result))

        if "actual_comparison" in result.data:
            st.markdown("**Actual Comparison**")
            st.json(result.data["actual_comparison"])

        if "top_contributing_features" in result.data:
            top_df = result.data["top_contributing_features"]
            if top_df is not None and not top_df.empty:
                st.markdown("**Top SHAP Contributing Features**")
                st.dataframe(top_df, use_container_width=True)

        if "sensitivity_results" in result.data and result.data["sensitivity_results"]:
            st.markdown("**Sensitivity Result**")
            for sens in result.data["sensitivity_results"]:
                st.write(f"Feature: {sens['target_feature']}")
                st.dataframe(sens["sweep"], use_container_width=True)

        if "sensitivity" in result.data:
            sens = result.data["sensitivity"]
            st.markdown("**Sensitivity Result**")
            st.write(f"Feature: {sens['target_feature']}")
            st.dataframe(sens["sweep"], use_container_width=True)

        if "sensitivity_comparison" in result.data:
            st.markdown("**Sensitivity Comparison**")
            st.dataframe(result.data["sensitivity_comparison"], use_container_width=True)

        if "comparison" in result.data:
            st.markdown("**Comparison**")
            st.json(result.data["comparison"])

        if "actual_value" in result.data:
            st.markdown("**Actual Value**")
            st.json(result.data["actual_value"])

        if "wafer_average" in result.data:
            st.markdown("**Wafer Average**")
            st.json(result.data["wafer_average"])

    if rag_chunks:
        st.markdown("**RAG Sources**")
        for c in rag_chunks:
            st.markdown(f"- `{c['source']}` · {c['heading']} (distance={c['distance']:.2f})")
            st.caption(c["text"][:300] + ("..." if len(c["text"]) > 300 else ""))
