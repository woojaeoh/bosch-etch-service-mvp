from __future__ import annotations

import numpy as np
import pandas as pd
from langchain_core.tools import tool

from agent.context import get_analysis_context
from services.analyst.comparison import compare_actual_values
from services.analyst.history_query import get_actual_value, get_previous_available_date
from services.analyst.point_change_analysis import analyze_point_change
from services.analyst.sensitivity_analysis import run_feature_sensitivity as _run_feature_sensitivity
from services.analyst.shap_analysis import get_point_shap
from rag.retrieval import retrieve

# Tool은 새 분석 알고리즘을 작성하지 않는다. services/analyst/*의 검증된 함수를
# 그대로 호출하고, 결과를 JSON-like dict/list로 변환해 반환하는 얇은 어댑터만 둔다.


def _to_jsonable(value):
    """numpy 스칼라/배열을 JSON 직렬화 가능한 순수 Python 타입으로 변환한다.

    기존 services/analyst 함수들은 Streamlit UI(st.dataframe/st.json)에서 문제없이
    쓰이도록 numpy 타입을 그대로 반환하는데, LLM tool_result로 넘길 때는 JSON
    직렬화가 필요하다. 계산 로직은 건드리지 않고 이 어댑터 레벨에서만 변환한다.
    """
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.ndarray):
        return _to_jsonable(value.tolist())
    return value


def _df_to_records(df: pd.DataFrame | None) -> list[dict]:
    if df is None or df.empty:
        return []
    return _to_jsonable(df.to_dict(orient="records"))


@tool
def get_wafer_measurement(
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict:
    """특정 date/point의 실측 Si Etch Depth 값을 조회한다.

    wafer_number가 없으면 해당 Lot의 wafer 평균을 반환한다.
    date는 'YYYY_MM_DD' 형식, point_id는 'Point 03'과 같은 형식이어야 한다.
    """
    ctx = get_analysis_context()
    if date not in ctx.available_dates:
        return {"error": f"존재하지 않는 날짜입니다: {date}", "available_dates": ctx.available_dates}
    return _to_jsonable(get_actual_value(ctx.history_dataset, date, point_id, lot_number, wafer_number))


@tool
def compare_etch_depth(
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict:
    """특정 date/point의 실측값을 '데이터가 존재하는 직전 날짜'와 비교한다.

    반환: {current, previous, delta, percent_delta}
    """
    ctx = get_analysis_context()
    if date not in ctx.available_dates:
        return {"error": f"존재하지 않는 날짜입니다: {date}", "available_dates": ctx.available_dates}

    previous_date = get_previous_available_date(ctx.available_dates, date)
    if previous_date is None:
        return {"error": f"{date}보다 이전 비교 가능한 날짜가 없습니다."}

    current = get_actual_value(ctx.history_dataset, date, point_id, lot_number, wafer_number)
    previous = get_actual_value(
        ctx.history_dataset, previous_date, point_id, lot_number, wafer_number
    )
    return _to_jsonable(compare_actual_values(current, previous))


@tool
def analyze_etch_change(
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict:
    """특정 date/point의 Etch Depth 변화 원인을 종합 분석한다 (CAUSE_EXPLAIN 본체).

    내부적으로 실측값 비교 -> feature 변화 -> SHAP 비교 -> 기여 feature 랭킹 ->
    top feature sensitivity까지 한 번에 계산한다. 새로운 계산은 하지 않고
    services/analyst/point_change_analysis.analyze_point_change를 그대로 호출한다.
    """
    ctx = get_analysis_context()
    if date not in ctx.available_dates:
        return {"error": f"존재하지 않는 날짜입니다: {date}", "available_dates": ctx.available_dates}

    result = analyze_point_change(
        ctx.model,
        ctx.history_dataset,
        ctx.point_feature_dataset,
        ctx.feature_columns,
        ctx.feature_ranges,
        ctx.available_dates,
        date,
        point_id,
        lot_number=lot_number,
        wafer_number=wafer_number,
    )
    if result is None:
        return {"error": "원인 분석에 실패했습니다."}
    if "error" in result:
        return result

    result = dict(result)
    result["top_contributing_features"] = _df_to_records(result.get("top_contributing_features"))
    result["sensitivity_results"] = [
        {**sens, "sweep": _df_to_records(sens.get("sweep"))}
        for sens in result.get("sensitivity_results", [])
    ]
    return _to_jsonable(result)


@tool
def get_feature_contributions(
    date: str,
    point_id: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> list[dict]:
    """특정 date/point의 모델 예측에 대한 local SHAP feature contribution을 조회한다.

    반환은 |SHAP| 내림차순 [{feature, feature_value, shap_value, abs_shap}, ...].
    SHAP은 모델 예측 기여도이며 물리적 인과관계를 증명하지 않는다.
    """
    ctx = get_analysis_context()
    if date not in ctx.available_dates:
        return [{"error": f"존재하지 않는 날짜입니다: {date}"}]

    shap_df = get_point_shap(
        ctx.model,
        ctx.point_feature_dataset,
        ctx.feature_columns,
        date,
        point_id,
        lot_number,
        wafer_number,
    )
    if shap_df is None:
        return [{"error": "해당 date/point 조합의 데이터를 찾지 못했습니다."}]
    return _df_to_records(shap_df)


@tool
def run_feature_sensitivity(
    date: str,
    point_id: str,
    target_feature: str,
    lot_number: int | None = None,
    wafer_number: int | None = None,
) -> dict:
    """특정 date/point에서 target_feature를 P05~P95 구간으로 바꿨을 때 모델 예측이 어떻게 변하는지 계산한다.

    Sensitivity는 모델의 what-if 반응이며 최적 recipe 추천이 아니다.
    """
    ctx = get_analysis_context()
    if date not in ctx.available_dates:
        return {"error": f"존재하지 않는 날짜입니다: {date}"}
    if target_feature not in ctx.feature_columns:
        return {"error": f"존재하지 않는 feature입니다: {target_feature}"}

    result = _run_feature_sensitivity(
        ctx.model,
        ctx.point_feature_dataset,
        ctx.feature_columns,
        ctx.feature_ranges,
        date,
        point_id,
        target_feature,
        lot_number=lot_number,
        wafer_number=wafer_number,
    )
    if result is None:
        return {"error": "해당 date/point 조합의 데이터를 찾지 못했습니다."}

    result = dict(result)
    result["sweep"] = _df_to_records(result.get("sweep"))
    return _to_jsonable(result)


_TECHNICAL_DOCUMENT_TYPES = ["technical_document", "process_standard", "equipment_manual", "defect_report"]
_TROUBLESHOOTING_DOCUMENT_TYPES = ["troubleshooting"]


@tool
def search_technical_documents(query: str, top_k: int = 4) -> list[dict]:
    """[Phase 9 Experiment C 기준 미사용 - search_rag_documents로 통합됨, 비교/롤백용으로 보존]

    Recipe 변경 절차, 설비 알람 대응 절차, 과거 결함(Defect) 사례 리포트를 의미 검색한다.

    document_type이 process_standard/equipment_manual/defect_report인 문서만
    대상으로 한다. 특정 증상(Chamber Pressure Drift, RF Reflected Power 상승,
    Helium Backside Pressure 이상 등)이 발생했을 때 "무엇을 점검해야 하는지"를
    묻는 질문은 이 Tool이 아니라 search_troubleshooting_cases를 써야 한다 -
    그런 증상별 점검 가이드는 전부 troubleshooting 문서이며 이 Tool의 검색
    대상에 포함되지 않는다. 이 Tool은 "Recipe를 바꾸려면 어떤 절차를 거쳐야
    하나", "설비 알람이 울리면 어떤 순서로 대응하나", "과거에 있었던 특정
    결함 사례가 어땠나" 같은 질문에 적합하다.
    반환: [{text, source, heading, distance, document_type, title, document_id}, ...]
    (distance 작을수록 유사, 문서 원문 그대로)
    """
    return retrieve(query, top_k=top_k, document_types=_TECHNICAL_DOCUMENT_TYPES)


@tool
def search_troubleshooting_cases(query: str, top_k: int = 4) -> list[dict]:
    """[Phase 9 Experiment C 기준 미사용 - search_rag_documents로 통합됨, 비교/롤백용으로 보존]

    특정 증상/이상 현상이 발생했을 때 확인해야 할 점검 항목을 의미 검색한다.

    document_type이 troubleshooting인 문서만 대상으로 한다. "Chamber Pressure
    Drift", "RF Reflected Power가 높아짐", "Helium Backside Pressure 이상" 같은
    증상/장애명 자체를 단독으로 묻는 질문("~는 어떤 증상이야?", "~가 발생하면
    무엇을 확인해야 하나?")에는 이 Tool을 우선 고려하라(search_technical_documents가
    아니다). 질문이 공정 데이터 분석, MES 조회 등 다른 요청과 함께 증상/장애명을
    언급하는 경우(MIXED 질문)에는 이 Tool 호출에 더해 그 다른 요청에 필요한
    Tool도 반드시 함께 호출하라 - 두 종류의 Tool을 모두 호출하는 것이 정답이며,
    하나를 호출한다고 다른 하나를 생략해서는 안 된다.
    반환: [{text, source, heading, distance, document_type, title, document_id}, ...]
    (distance 작을수록 유사, 문서 원문 그대로)
    """
    return retrieve(query, top_k=top_k, document_types=_TROUBLESHOOTING_DOCUMENT_TYPES)


@tool
def search_rag_documents(query: str, top_k: int = 4) -> list[dict]:
    """Recipe 변경 절차, 설비 알람 대응 절차, 결함 사례 리포트, 증상/이상 현상 발생 시
    점검 항목 등 모든 사내 기술 문서를 의미 검색한다.

    과거에는 기술 문서(process_standard/equipment_manual/defect_report)와
    troubleshooting 문서를 서로 다른 Tool로 나눴으나, 그 구분을 LLM이 Tool
    선택 단계에서 판단하게 하지 않기 위해 하나로 통합했다. document_type
    제한 없이 전체 문서를 대상으로 검색하며, 결과의 document_type 필드로
    기술 문서/troubleshooting 문서를 사후에 구분할 수 있다. RAG 문서 검색이
    필요하면 증상/장애명 질문이든 절차/사례 질문이든 이 Tool 하나만 호출하라.
    질문이 공정 데이터 분석, MES 조회 등 다른 요청과 함께 RAG 문서 검색을
    필요로 하는 경우(MIXED 질문)에는 이 Tool 호출에 더해 그 다른 요청에
    필요한 Tool도 반드시 함께 호출하라 - 하나를 호출한다고 다른 하나를
    생략해서는 안 된다.
    반환: [{text, source, heading, distance, document_type, title, document_id}, ...]
    (distance 작을수록 유사, 문서 원문 그대로)
    """
    return retrieve(query, top_k=top_k, document_types=None)


ALL_TOOLS = [
    get_wafer_measurement,
    compare_etch_depth,
    analyze_etch_change,
    get_feature_contributions,
    run_feature_sensitivity,
    search_rag_documents,
]
