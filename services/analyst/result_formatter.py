from __future__ import annotations

from services.analyst.dispatcher import AnalysisResult
from services.analyst.intent_router import Intent

DISCLAIMER = (
    "SHAP 및 sensitivity 결과는 모델 예측 행동을 설명하는 것이며, "
    "실제 물리적 인과관계를 직접 증명하지 않습니다."
)


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "N/A"
    return f"{value:.{digits}f}"


def format_value_lookup(result: AnalysisResult) -> str:
    data = result.data
    if "actual_value" in data:
        v = data["actual_value"]
        basis = "Lot 내 Wafer 평균" if v["is_lot_average"] else f"Wafer {v['wafer_number']}"
        return (
            f"[실측 조회 결과]\n"
            f"date={v['date']}, lot={v.get('lot_number')}, point={v['point_id']} ({basis})\n"
            f"Actual Si Etch = {_fmt(v['value'])} (n_wafers={v['n_wafers']})"
        )
    if "wafer_average" in data:
        v = data["wafer_average"]
        return (
            f"[Wafer 평균 조회 결과]\n"
            f"date={v['date']}, lot={v['lot_number']}, wafer={v['wafer_number']}\n"
            f"mean={_fmt(v['mean'])}, std={_fmt(v['std'])}, n_points={v['n_points']}"
        )
    return "[값 조회 결과 없음]"


def format_change_compare(result: AnalysisResult) -> str:
    comp = result.data.get("comparison")
    if not comp:
        return "[비교 결과 없음]"
    cur, prev = comp["current"], comp["previous"]
    lines = [
        "[실측값 비교 결과]",
        f"Point {cur['point_id']}",
        f"이전 ({prev['date']}): {_fmt(prev['value'])}",
        f"현재 ({cur['date']}): {_fmt(cur['value'])}",
    ]
    if comp["delta"] is not None:
        lines.append(f"변화량: {comp['delta']:+.4f} ({comp['percent_delta']:+.2f}%)")
    return "\n".join(lines)


def format_sensitivity(result: AnalysisResult) -> str:
    comparison_df = result.data.get("sensitivity_comparison")
    if comparison_df is not None:
        if comparison_df.empty:
            return "[Sensitivity 비교 결과 없음]"
        lines = [
            f"[Feature Sensitivity 비교 결과] date={result.data.get('date')}, "
            f"point={result.data.get('point_id')}",
            "질문에 매칭된 Feature가 여러 개라 전부 비교합니다:",
        ]
        for _, row in comparison_df.iterrows():
            lines.append(
                f"- {row['feature']}: P05~P95 구간 예측값 변화폭 "
                f"{row['prediction_range']:.4f} (P05→P95 방향 변화 {row['p05_to_p95_delta']:+.4f})"
            )
        lines.append(
            f"\n가장 민감하게 반응한 Feature: {comparison_df.iloc[0]['feature']}"
        )
        return "\n".join(lines)

    sens = result.data.get("sensitivity")
    if not sens:
        return "[Sensitivity 결과 없음]"
    dist = sens["distribution"]
    summary = sens["summary"]
    lines = [
        "[Feature Sensitivity 결과]",
        f"date={sens['date']}, point={sens['point_id']}, feature={sens['target_feature']}",
        f"현재 값={_fmt(dist['current_value'])} (P05={_fmt(dist['p05'])}, P95={_fmt(dist['p95'])})",
        f"Current Prediction={_fmt(summary['current_prediction'])}",
        f"P05 Prediction={_fmt(summary['p05_prediction'])}, P95 Prediction={_fmt(summary['p95_prediction'])}",
        f"P05→P95 변화량={summary['p05_to_p95_delta']:+.4f}",
    ]
    if dist["out_of_range"]:
        lines.append("주의: 현재 값이 학습 데이터 P05~P95 범위를 벗어납니다.")
    return "\n".join(lines)


def format_cause_explain(result: AnalysisResult) -> str:
    data = result.data
    comp = data.get("actual_comparison")
    top_features = data.get("top_contributing_features")

    lines = ["[원인 분석 결과]"]
    if comp:
        cur, prev = comp["current"], comp["previous"]
        lines.append(f"Point {data.get('point_id')}")
        lines.append(f"이전 ({prev['date']}): {_fmt(prev['value'])}")
        lines.append(f"현재 ({cur['date']}): {_fmt(cur['value'])}")
        if comp["delta"] is not None:
            lines.append(f"실측 변화량: {comp['delta']:+.4f}")

    if top_features is not None and not top_features.empty:
        lines.append("\n주요 기여 Feature (SHAP + 변화량 기준 랭킹):")
        for _, row in top_features.iterrows():
            lines.append(
                f"{int(row['rank'])}. {row['feature']}: "
                f"값 {row['previous_value']:.4f} → {row['current_value']:.4f} "
                f"(Δ{row['delta']:+.4f}), "
                f"SHAP {row['previous_shap']:+.4f} → {row['current_shap']:+.4f} "
                f"(ΔSHAP{row['shap_delta']:+.4f})"
            )

    sensitivity_results = data.get("sensitivity_results") or []
    for sens in sensitivity_results:
        summary = sens["summary"]
        lines.append(
            f"\nSensitivity ({sens['target_feature']}): "
            f"P05~P95 구간에서 예측값이 {summary['p05_to_p95_delta']:+.4f} 변화"
        )

    return "\n".join(lines)


_FORMATTERS = {
    Intent.VALUE_LOOKUP: format_value_lookup,
    Intent.CHANGE_COMPARE: format_change_compare,
    Intent.CAUSE_EXPLAIN: format_cause_explain,
    Intent.SENSITIVITY: format_sensitivity,
}


def format_analysis_result(result: AnalysisResult) -> str:
    """AnalysisResult를 LLM 프롬프트에 넣을 사람이 읽을 수 있는 텍스트로 변환한다.

    MIXED는 CAUSE_EXPLAIN과 동일한 데이터 구조를 사용하므로 같은 포매터를 쓴다.
    """
    if result.error:
        return f"[분석 실패] {result.error}"

    intent = Intent.CAUSE_EXPLAIN if result.intent == Intent.MIXED else result.intent
    formatter = _FORMATTERS.get(intent)
    if formatter is None:
        return "[표시할 구조화 분석 결과 없음]"
    return formatter(result)
