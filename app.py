import streamlit as st

st.set_page_config(
    page_title="BOSCH Etch Intelligence",
    page_icon="⚙️",
    layout="wide",
)

st.title("⚙️ BOSCH Etch Intelligence")
st.caption("Manufacturing AI 분석 서비스")

st.markdown(
    """
    과거 Wafer의 실제 89-point Etch Depth 분포를 탐색하고, 변화가 발생한 위치의 모델 기여 Feature를
    분석하며, 관심 Process Feature를 조절했을 때 Etch Depth가 어떻게 달라지는지 확인할 수 있는
    서비스입니다.

    **왼쪽 Pages**
    - **History Explorer**: 실제 89-point Si Etch Depth 측정값 탐색, Date/Lot 비교
    - **Feature Sensitivity**: 특정 Point의 SHAP 기여 Feature 확인, 관측 범위 내 sensitivity 분석
    - **AI Assistant**: 실측 데이터 + SHAP + Sensitivity 분석 결과를 자연어로 질의응답
    """
)
