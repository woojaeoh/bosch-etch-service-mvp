from __future__ import annotations

import streamlit as st

from agent.runtime import run_agent_query
from services.analyst.intent_router import Intent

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
    try:
        response = run_agent_query(question)
    except Exception as exc:
        st.error(str(exc))
        st.stop()

rag_chunks = response.sources
analysis_data = response.analysis_result

st.markdown("### AI 답변")
st.markdown(response.answer)

if response.intent in (Intent.KNOWLEDGE_RAG.value, Intent.MIXED.value) and rag_chunks:
    st.markdown("###### 근거 문서")
    for source in sorted({c["source"] for c in rag_chunks}):
        st.caption(f"- {source}")

with st.expander("🔍 분석 상세 보기"):
    st.markdown("**Request ID**")
    st.code(response.request_id)

    st.markdown("**Intent**")
    st.code(response.intent)

    st.markdown("**Routing Source**")
    st.code(response.routing_source)
    if response.fallback_reason:
        st.caption(f"Fallback 이유: {response.fallback_reason}")

    st.markdown("**Parsed Entities**")
    st.json(response.entities)

    if response.analysis_calls:
        st.markdown("**Analysis Calls** (dispatch() 기반 구조화 분석 - 실제 LLM Tool Calling 아님)")
        st.json([ac.model_dump() for ac in response.analysis_calls])

    if response.retrieval is not None:
        st.markdown("**Retrieval**")
        st.json(response.retrieval.model_dump(exclude={"sources"}))

    st.markdown("**Timings (ms)**")
    st.json(response.timings)

    if response.status != "SUCCESS":
        st.markdown("**Error**")
        st.warning(f"status={response.status} error_type={response.error_type}: {response.answer}")

    if analysis_data:
        if "actual_comparison" in analysis_data:
            st.markdown("**Actual Comparison**")
            st.json(analysis_data["actual_comparison"])

        if "top_contributing_features" in analysis_data:
            top_df = analysis_data["top_contributing_features"]
            if top_df is not None and not top_df.empty:
                st.markdown("**Top SHAP Contributing Features**")
                st.dataframe(top_df, use_container_width=True)

        if "sensitivity_results" in analysis_data and analysis_data["sensitivity_results"]:
            st.markdown("**Sensitivity Result**")
            for sens in analysis_data["sensitivity_results"]:
                st.write(f"Feature: {sens['target_feature']}")
                st.dataframe(sens["sweep"], use_container_width=True)

        if "sensitivity" in analysis_data:
            sens = analysis_data["sensitivity"]
            st.markdown("**Sensitivity Result**")
            st.write(f"Feature: {sens['target_feature']}")
            st.dataframe(sens["sweep"], use_container_width=True)

        if "sensitivity_comparison" in analysis_data:
            st.markdown("**Sensitivity Comparison**")
            st.dataframe(analysis_data["sensitivity_comparison"], use_container_width=True)

        if "comparison" in analysis_data:
            st.markdown("**Comparison**")
            st.json(analysis_data["comparison"])

        if "actual_value" in analysis_data:
            st.markdown("**Actual Value**")
            st.json(analysis_data["actual_value"])

        if "wafer_average" in analysis_data:
            st.markdown("**Wafer Average**")
            st.json(analysis_data["wafer_average"])

    if rag_chunks:
        st.markdown("**RAG Sources**")
        for c in rag_chunks:
            st.markdown(f"- `{c['source']}` · {c['heading']} (distance={c['distance']:.2f})")
            st.caption(c["text"][:300] + ("..." if len(c["text"]) > 300 else ""))
