from __future__ import annotations

import logging
import time

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.tool_policy import get_allowed_tools
from agent.tracing import ToolCallTrace
from services.analyst.dispatcher import AnalysisResult
from services.analyst.entity_parser import ParsedEntities
from services.analyst.intent_router import Intent

logger = logging.getLogger(__name__)

# Tool 함수 이름 -> AnalysisResult.data에 결과를 담을 때 쓸 key. 이 매핑은 services/analyst
# 함수들이 이미 반환하는 dict 구조(_handle_value_lookup 등 dispatcher.py의 기존 구조)와
# 동일하게 맞춰, agent/services/analyst/result_formatter.format_analysis_result()와
# agent/runtime._extract_measurements()를 전혀 수정하지 않고 그대로 재사용하기 위함이다.
_RAG_TOOL_NAMES = {"search_technical_documents", "search_troubleshooting_cases"}

# V4 Phase 6: MES Tool은 BOSCH 분석 Tool과 반환 구조가 다르다(status/source_type/
# data_provenance/data/error로 이미 감싸져 있음 - agent/mes_tools.py 참고). 분석
# Tool처럼 특정 분석 key로 다시 감싸지 않고 "mes_result"라는 고정 key 하나로만
# 담는다(여러 MES Tool이 한 번에 호출돼도 서로 덮어쓰지 않도록 Phase 7에서 필요하면
# 리스트로 확장할 수 있지만, 이번 Phase는 MES_LOOKUP에서 Tool 1개만 선택되는 것을
# 전제로 한다).
_MES_TOOL_NAMES = {"get_mes_lot_summary", "get_mes_equipment_events", "get_mes_recipe", "get_mes_yield"}

_TOOL_CALLING_PROMPT = """당신은 BOSCH 반도체 식각(Etch) 공정 분석 어시스턴트의 Tool 선택기입니다.
사용자 질문에 답하기 위해 아래 제공된 Tool 중 필요한 것만 호출하세요.
- Tool에 없는 기능은 추측하지 말고, 제공된 Tool로만 답을 구성하세요.
- 질문에 날짜/Point/Lot/Wafer가 명시돼 있으면 그 값을 그대로 Tool 인자로 넘기세요.
- date는 'YYYY_MM_DD' 형식, point_id는 'Point 03' 형식으로 넘기세요.

참고(질문 분류기가 이미 추출한 entity, 비어있으면 null):
date={date}, point_id={point_id}, lot_number={lot_number}, wafer_number={wafer_number}, features={features}

질문: {question}
"""


def _entities_prompt_values(entities: ParsedEntities) -> dict:
    return {
        "date": entities.date,
        "point_id": entities.point_id,
        "lot_number": entities.lot_number,
        "wafer_number": entities.wafer_number,
        "features": entities.features,
    }


def _tool_result_to_analysis_data(tool_name: str, tool_result: dict) -> dict:
    """Tool 실행 결과(JSON-like dict)를 기존 AnalysisResult.data 구조로 감싼다.

    agent/tools.py의 각 Tool은 services/analyst/dispatcher.py의 _handle_*()가 만드는
    것과 동일한 원본 함수를 호출하므로, 반환값을 어떤 key로 감싸야 하는지는
    dispatcher.py를 그대로 참고한 고정 매핑이다. 분석 계산 자체는 다시 하지 않는다.

    주의: agent/tools.py의 Tool들은 LangChain tool_result 직렬화를 위해 DataFrame을
    이미 list[dict]로 변환해 반환한다(_df_to_records). services/analyst/result_formatter의
    기존 포매터(format_cause_explain 등)는 DataFrame(.empty/.iterrows())을 기대하므로
    그 포매터는 그대로 두고, Tool Calling 경로에서는 _format_tool_analysis_data()로
    별도 텍스트 변환을 한다(포맷팅은 분석 로직이 아니므로 재구현 금지 원칙과 무관하다).
    """
    if tool_name == "get_wafer_measurement":
        if "mean" in tool_result:
            return {"wafer_average": tool_result}
        return {"actual_value": tool_result}
    if tool_name == "compare_etch_depth":
        return {"comparison": tool_result}
    if tool_name == "analyze_etch_change":
        return dict(tool_result)
    if tool_name == "run_feature_sensitivity":
        return {"sensitivity": tool_result}
    if tool_name in _MES_TOOL_NAMES:
        return {"mes_result": tool_result, "mes_tool_name": tool_name}
    return {"tool_result": tool_result}


def _fmt(value, digits: int = 4) -> str:
    if value is None:
        return "N/A"
    return f"{value:.{digits}f}"


def _format_actual_value_section(data: dict) -> str | None:
    if "actual_value" not in data:
        return None
    v = data["actual_value"]
    basis = "Lot 내 Wafer 평균" if v.get("is_lot_average") else f"Wafer {v.get('wafer_number')}"
    return (
        f"[실측 조회 결과]\n"
        f"date={v.get('date')}, lot={v.get('lot_number')}, point={v.get('point_id')} ({basis})\n"
        f"Actual Si Etch = {_fmt(v.get('value'))} (n_wafers={v.get('n_wafers')})"
    )


def _format_wafer_average_section(data: dict) -> str | None:
    if "wafer_average" not in data:
        return None
    v = data["wafer_average"]
    return (
        f"[Wafer 평균 조회 결과]\n"
        f"date={v.get('date')}, lot={v.get('lot_number')}, wafer={v.get('wafer_number')}\n"
        f"mean={_fmt(v.get('mean'))}, std={_fmt(v.get('std'))}, n_points={v.get('n_points')}"
    )


def _format_comparison_section(data: dict) -> str | None:
    if "comparison" not in data:
        return None
    comp = data["comparison"]
    cur, prev = comp.get("current") or {}, comp.get("previous") or {}
    lines = [
        "[실측값 비교 결과]",
        f"Point {cur.get('point_id')}",
        f"이전 ({prev.get('date')}): {_fmt(prev.get('value'))}",
        f"현재 ({cur.get('date')}): {_fmt(cur.get('value'))}",
    ]
    if comp.get("delta") is not None:
        lines.append(f"변화량: {comp['delta']:+.4f} ({comp.get('percent_delta', 0):+.2f}%)")
    return "\n".join(lines)


def _format_sensitivity_section(data: dict) -> str | None:
    if "sensitivity" not in data:
        return None
    sens = data["sensitivity"]
    dist, summary = sens.get("distribution", {}), sens.get("summary", {})
    lines = [
        "[Feature Sensitivity 결과]",
        f"date={sens.get('date')}, point={sens.get('point_id')}, feature={sens.get('target_feature')}",
        f"현재 값={_fmt(dist.get('current_value'))} (P05={_fmt(dist.get('p05'))}, P95={_fmt(dist.get('p95'))})",
        f"Current Prediction={_fmt(summary.get('current_prediction'))}",
        f"P05 Prediction={_fmt(summary.get('p05_prediction'))}, "
        f"P95 Prediction={_fmt(summary.get('p95_prediction'))}",
        f"P05→P95 변화량={summary.get('p05_to_p95_delta', 0):+.4f}",
    ]
    if dist.get("out_of_range"):
        lines.append("주의: 현재 값이 학습 데이터 P05~P95 범위를 벗어납니다.")
    return "\n".join(lines)


def _format_cause_explain_section(data: dict) -> str | None:
    if "top_contributing_features" not in data and "actual_comparison" not in data:
        return None
    lines = ["[원인 분석 결과]"]
    comp = data.get("actual_comparison")
    if comp:
        cur, prev = comp.get("current") or {}, comp.get("previous") or {}
        lines.append(f"Point {data.get('point_id')}")
        lines.append(f"이전 ({prev.get('date')}): {_fmt(prev.get('value'))}")
        lines.append(f"현재 ({cur.get('date')}): {_fmt(cur.get('value'))}")
        if comp.get("delta") is not None:
            lines.append(f"실측 변화량: {comp['delta']:+.4f}")

    top_features = data.get("top_contributing_features") or []
    if top_features:
        lines.append("\n주요 기여 Feature (SHAP + 변화량 기준 랭킹):")
        for row in top_features:
            lines.append(
                f"{int(row['rank'])}. {row['feature']}: "
                f"값 {row['previous_value']:.4f} → {row['current_value']:.4f} "
                f"(Δ{row['delta']:+.4f}), "
                f"SHAP {row['previous_shap']:+.4f} → {row['current_shap']:+.4f} "
                f"(ΔSHAP{row['shap_delta']:+.4f})"
            )

    for sens in data.get("sensitivity_results") or []:
        summary = sens["summary"]
        lines.append(
            f"\nSensitivity ({sens['target_feature']}): "
            f"P05~P95 구간에서 예측값이 {summary['p05_to_p95_delta']:+.4f} 변화"
        )
    return "\n".join(lines)


def _format_mes_section(data: dict) -> str | None:
    if "mes_result" not in data:
        return None
    return _format_mes_result(data["mes_tool_name"], data["mes_result"])


# V4 Phase 7: Multi-Source 질문에서는 analysis_data가 여러 Tool의 결과를 동시에
#담을 수 있다(예: analyze_etch_change + get_mes_lot_summary가 한 질문에서 함께
# 성공). 기존 if/elif 체인은 첫 번째로 매칭되는 섹션만 반환해 나머지 출처가
# 조용히 사라지는 버그가 있었다(V4 Phase 7에서 실제로 발견) - 그래서 매칭되는
# 모든 섹션을 각각 포매팅해 순서대로 이어붙인다. 각 섹션은 서로 다른 데이터
# 출처([실측 조회 결과]=ANALYSIS, [MOCK MES ...]=MES_DB)이므로 구분된 블록으로
# 유지해야 provenance가 섞이지 않는다.
_SECTION_FORMATTERS = [
    _format_actual_value_section,
    _format_wafer_average_section,
    _format_comparison_section,
    _format_sensitivity_section,
    _format_cause_explain_section,
    _format_mes_section,
]


def format_tool_analysis_data(data: dict) -> str:
    """Tool Calling 경로의 analysis_data(list[dict] 기반)를 사람이 읽는 텍스트로 변환한다.

    services/analyst/result_formatter.format_analysis_result()와 동일한 수치/문구를
    내지만, 입력이 DataFrame이 아니라 Tool이 이미 JSON화한 list[dict]라는 차이만 반영한다.
    여러 Tool 결과가 동시에 있으면(Multi-Source) 매칭되는 모든 섹션을 순서대로 이어붙인다.
    """
    sections = [fmt(data) for fmt in _SECTION_FORMATTERS]
    sections = [s for s in sections if s is not None]
    if not sections:
        return "[표시할 구조화 분석 결과 없음]"
    return "\n\n".join(sections)


def _format_mes_result(tool_name: str, mes_result: dict) -> str:
    """MES Tool 결과(agent/mes_tools.py가 반환하는 status/source_type/data_provenance/
    data/error 구조)를 텍스트로 변환한다. 어떤 분기를 타든 [MOCK MES ...] 라는
    접두사와 data_provenance를 항상 남겨, 최종 답변 생성 단계(rag/assistant.py)가
    이 수치를 실제 공장 이력처럼 서술하지 않도록 provenance를 텍스트에도 보존한다.
    """
    status = mes_result.get("status")
    provenance = mes_result.get("data_provenance", "MOCK_GENERATED")

    if status != "SUCCESS":
        requested = mes_result.get("requested", {})
        return (
            f"[MOCK MES 조회 결과: {status}] ({provenance})\n"
            f"요청: {requested}\n"
            f"{mes_result.get('error')}"
        )

    data = mes_result.get("data")
    if tool_name == "get_mes_lot_summary":
        lot = data.get("lot", {})
        equipment = data.get("equipment") or {}
        recipe = data.get("recipe") or {}
        yield_info = data.get("yield") or {}
        return (
            f"[MOCK MES Lot Summary] ({provenance})\n"
            f"lot_number={lot.get('lot_number')}, process_date={lot.get('process_date')}, "
            f"scenario_tag={lot.get('scenario_tag')}\n"
            f"장비: {equipment.get('equipment_name')} ({equipment.get('equipment_id')})\n"
            f"Recipe: {recipe.get('recipe_name')} ({recipe.get('recipe_id')})\n"
            f"수율: {yield_info.get('yield_rate_percent')}% "
            f"(good {yield_info.get('good_wafers')}/{yield_info.get('total_wafers')})"
        )
    if tool_name == "get_mes_equipment_events":
        if not data:
            return f"[MOCK MES 설비 이벤트] ({provenance})\n해당 Lot에서 기록된 이벤트가 없습니다."
        lines = [f"[MOCK MES 설비 이벤트] ({provenance})"]
        for ev in data:
            lines.append(
                f"- {ev.get('event_timestamp')} [{ev.get('severity')}] {ev.get('event_type')}: "
                f"{ev.get('description')}"
            )
        return "\n".join(lines)
    if tool_name == "get_mes_recipe":
        return (
            f"[MOCK MES Recipe] ({provenance})\n"
            f"recipe_id={data.get('recipe_id')}, recipe_name={data.get('recipe_name')}, "
            f"version={data.get('version')}, target_etch_depth_um={data.get('target_etch_depth_um')}"
        )
    if tool_name == "get_mes_yield":
        return (
            f"[MOCK MES Yield] ({provenance})\n"
            f"yield_rate_percent={data.get('yield_rate_percent')}%, "
            f"good_wafers={data.get('good_wafers')}/{data.get('total_wafers')}"
        )
    return f"[MOCK MES 조회 결과] ({provenance})\n{data}"


def _summarize_tool_result(tool_result) -> str:
    text = str(tool_result)
    return text if len(text) <= 300 else text[:300] + "...(truncated)"


def _source_type_for_tool(tool_name: str) -> str:
    """ToolCallTrace.source_type 값을 Tool 이름으로 결정한다(ANALYSIS/MES_DB/RAG 중 하나)."""
    if tool_name in _MES_TOOL_NAMES:
        return "MES_DB"
    if tool_name in _RAG_TOOL_NAMES:
        return "RAG"
    return "ANALYSIS"


_MAX_TOOL_CALLING_ITERATIONS = 2


def _execute_tool_calls(
    tool_calls: list,
    allowed_by_name: dict,
    messages: list,
) -> tuple[list[ToolCallTrace], dict, list[dict], bool]:
    """tool_calls 1회분을 실행하고 ToolMessage를 messages에 그대로 append한다.

    여러 iteration에서 공통으로 쓰는 "호출 실행 + Trace 기록 + 성공분 수집" 로직을
    한 곳에만 둔다(최초 1차 호출과 이후 추가 호출이 서로 다른 코드를 타면 Trace
    분류 기준이 미세하게 갈라질 위험이 있기 때문).
    """
    traces: list[ToolCallTrace] = []
    analysis_data: dict = {}
    rag_chunks: list[dict] = []
    any_success = False

    for call in tool_calls:
        tool_name = call["name"]
        tool_args = call.get("args", {})

        # 허용 Tool schema만 LLM에 노출하고(bind_tools(allowed_tools)), 실행 직전에
        # allowlist를 한 번 더 재검사한다. 자유 ReAct 금지의 구조적 강제 지점은 이
        # 재검사이며, LLM이 어떤 이름을 생성해 오든 allowed_by_name에 없으면 실행하지
        # 않고 아래에서 FORBIDDEN으로 기록만 남긴다.
        if tool_name not in allowed_by_name:
            traces.append(
                ToolCallTrace(
                    tool_name=tool_name,
                    arguments=tool_args,
                    allowed=False,
                    success=False,
                    status="FORBIDDEN",
                    source_type=_source_type_for_tool(tool_name),
                    error_type="TOOL_NOT_ALLOWED_FOR_INTENT",
                )
            )
            continue

        tool = allowed_by_name[tool_name]
        t_start = time.perf_counter()
        try:
            tool_result = tool.invoke(tool_args)
        except Exception as exc:  # noqa: BLE001 - Tool 실행 실패를 Trace로 남기고 계속 진행
            latency_ms = (time.perf_counter() - t_start) * 1000
            traces.append(
                ToolCallTrace(
                    tool_name=tool_name,
                    arguments=tool_args,
                    allowed=True,
                    success=False,
                    status="ERROR",
                    source_type=_source_type_for_tool(tool_name),
                    latency_ms=round(latency_ms, 1),
                    error_type=str(exc),
                )
            )
            messages.append(
                ToolMessage(content=f"[tool error] {exc}", tool_call_id=call["id"])
            )
            continue
        latency_ms = (time.perf_counter() - t_start) * 1000

        messages.append(
            ToolMessage(content=_summarize_tool_result(tool_result), tool_call_id=call["id"])
        )

        # "error" 키의 존재가 아니라 값으로 판단한다. BOSCH Analysis Tool은 실패 시에만
        # error 키를 채워 넣지만, MES Tool(agent/mes_tools.py)은 성공해도 항상
        # {"error": None, ...} 형태로 키 자체를 갖고 있다 - 키 존재만 보면 MES Tool의
        # 모든 성공 결과가 ERROR로 잘못 분류된다(V4 Phase 6에서 실제로 발견한 버그).
        is_error_result = isinstance(tool_result, dict) and bool(tool_result.get("error"))
        is_error_result = is_error_result or (
            isinstance(tool_result, list) and tool_result and isinstance(tool_result[0], dict)
            and bool(tool_result[0].get("error"))
        )
        # MES Tool은 status 필드로 이미 SUCCESS/NOT_FOUND/INVALID_INPUT/DB_ERROR를
        # 구분해 반환한다(agent/mes_tools.py). NOT_FOUND는 "정상적으로 없음을
        # 확인한 것"이므로 EMPTY로, 그 외 실패 상태는 ERROR로 재해석한다.
        if isinstance(tool_result, dict) and tool_result.get("source_type") == "MES_DB":
            mes_status = tool_result.get("status")
            if mes_status == "NOT_FOUND":
                status = "EMPTY"
            elif mes_status == "SUCCESS":
                status = "SUCCESS"
            else:
                status = "ERROR"
        else:
            status = "ERROR" if is_error_result else ("EMPTY" if not tool_result else "SUCCESS")

        traces.append(
            ToolCallTrace(
                tool_name=tool_name,
                arguments=tool_args,
                allowed=True,
                success=not is_error_result and bool(tool_result),
                status=status,
                source_type=_source_type_for_tool(tool_name),
                tool_result_summary=_summarize_tool_result(tool_result),
                latency_ms=round(latency_ms, 1),
            )
        )

        is_mes_tool = tool_name in _MES_TOOL_NAMES
        # MES Tool의 NOT_FOUND(status=="EMPTY"로 재해석됨)는 "LLM이 올바른 Tool을
        # 골랐고 PostgreSQL 조회도 정상 실행됐지만 해당 Lot이 없다"는 정상적으로
        # 끝난 결과다. legacy dispatch() fallback으로 넘기면 "Tool Calling 자체가
        # 실패했다"는 전제의 엉뚱한 에러 메시지("legacy dispatch 미지원")로 덮여
        # 사용자가 원래 알아야 할 "lot_number 없음" 정보가 가려진다. 그래서 MES
        # Tool은 SUCCESS/EMPTY(NOT_FOUND) 모두 analysis_data로 채워 그대로 쓴다
        # (DB_ERROR/INVALID_INPUT일 때만 fallback - 이건 재시도할 다른 수단이
        # 없으므로 fallback해도 동일하게 에러로 끝난다).
        if status != "SUCCESS" and not (is_mes_tool and status == "EMPTY"):
            continue

        if tool_name in _RAG_TOOL_NAMES:
            rag_chunks.extend(tool_result)
        else:
            analysis_data.update(_tool_result_to_analysis_data(tool_name, tool_result))
        any_success = True

    return traces, analysis_data, rag_chunks, any_success


def run_tool_calling(
    question: str,
    intent: Intent,
    entities: ParsedEntities,
    llm: BaseChatModel,
    needs_rag: bool = False,
    needs_mes: bool = False,
) -> tuple[AnalysisResult | None, list[dict], list[ToolCallTrace], dict]:
    """Intent Policy로 제한된 Tool만 LLM에 노출해 실제 LangChain Tool Calling을 수행한다.

    흐름: Human -> AI(tool_calls 생성) -> Tool 실행 -> ToolMessage -> (아직 호출 안 된
    allowed tool이 남아 있으면) AI 재호출 -> Tool 실행 -> ... 최대
    _MAX_TOOL_CALLING_ITERATIONS회까지 반복한다.

    V4 Phase 9: 기존에는 1회 선택/실행만 하고, Tool 결과를 LLM에 왕복시키는 2차
    호출의 응답은 버렸다(Known Limitation). Phase 8 평가에서 Analysis+MES+RAG처럼
    최대 7개 Tool이 한 번에 노출되는 질문의 Tool Recall이 0%까지 떨어지는 것을
    확인한 뒤, 이 2차 호출을 "결과를 버리는 호출"에서 "실제로 추가 tool_calls를
    받아 실행하는 두 번째 selection"으로 바꿨다. 자유 ReAct(무제한 추론 루프)는
    여전히 금지한다 - allowed_tools 밖의 이름은 이전처럼 FORBIDDEN으로만 기록하고
    실행하지 않으며, iteration 수는 _MAX_TOOL_CALLING_ITERATIONS로 고정 상한을 둔다.

    V4 Phase 7: needs_rag/needs_mes는 Intent.MIXED일 때만 의미를 가진다(어떤
    데이터 소스 Tool 조합을 추가로 노출할지 agent.tool_policy.get_allowed_tools()가
    결정하는 데 쓰임).

    반환:
        (AnalysisResult | None, rag_chunks, tool_calls, llm_call_stats)
        - 구조화 분석 계열 tool이 성공하면 AnalysisResult를 만들어 반환(기존
          format_analysis_result/measurements 추출 경로를 그대로 재사용하기 위함).
        - RAG 계열 tool 결과는 rag_chunks 리스트로 모아 반환(기존 retrieve() 반환 형식과 동일).
        - 호출할 tool이 없거나(UNKNOWN), LLM이 tool_calls를 전혀 생성하지 않으면
          (None, [], [], llm_call_stats)를 반환해 호출자가 legacy dispatch() fallback으로
          넘어가게 한다.
        - llm_call_stats: {"llm_call_count": int, "first_call_ms": float,
          "second_call_ms": float | None} - second_call_ms는 2번째 LLM 호출(있었다면)의
          소요 시간만 가리킨다(3회차 이상은 llm_call_count에만 반영).
    """
    allowed_tools = get_allowed_tools(intent, needs_rag=needs_rag, needs_mes=needs_mes)
    if not allowed_tools:
        return None, [], [], {"llm_call_count": 0, "first_call_ms": None, "second_call_ms": None}

    allowed_by_name = {t.name: t for t in allowed_tools}
    llm_with_tools = llm.bind_tools(allowed_tools)

    prompt = _TOOL_CALLING_PROMPT.format(question=question, **_entities_prompt_values(entities))
    messages = [HumanMessage(content=prompt)]

    all_traces: list[ToolCallTrace] = []
    analysis_data: dict = {}
    rag_chunks: list[dict] = []
    any_success_overall = False
    called_tool_names: set[str] = set()

    llm_call_count = 0
    first_call_ms: float | None = None
    second_call_ms: float | None = None

    for iteration in range(_MAX_TOOL_CALLING_ITERATIONS):
        t_call_start = time.perf_counter()
        try:
            ai_message: AIMessage = llm_with_tools.invoke(messages)
        except Exception as exc:  # noqa: BLE001 - LLM 호출 실패는 전부 legacy fallback 대상
            logger.warning("Tool Calling LLM invoke 실패(iteration=%d): %s", iteration, exc)
            break
        call_ms = round((time.perf_counter() - t_call_start) * 1000, 1)
        llm_call_count += 1
        if iteration == 0:
            first_call_ms = call_ms
        elif iteration == 1:
            second_call_ms = call_ms

        tool_calls = ai_message.tool_calls or []
        if not tool_calls:
            # 1차부터 tool_calls가 없으면 legacy fallback 대상(기존 동작과 동일).
            # 2차 이상에서 tool_calls가 없는 것은 "이제 더 호출할 게 없다"는 정상
            # 종료 신호이므로 루프를 빠져나가되 지금까지 모은 결과는 그대로 쓴다.
            if iteration == 0:
                return None, [], [], {
                    "llm_call_count": llm_call_count,
                    "first_call_ms": first_call_ms,
                    "second_call_ms": second_call_ms,
                }
            break

        messages.append(ai_message)

        # allowed_tools 중 아직 한 번도 호출되지 않은 Tool만 추려 "아직 더 할 일이
        # 남았는지"를 판단한다(무한 루프 방지: 이미 호출한 Tool을 LLM이 같은
        # iteration 밖에서 또 요청해도 아래 _execute_tool_calls가 그대로 재실행은
        # 하지만, 다음 iteration 진입 여부는 "새로 호출된 Tool이 있었는지"로 판단).
        traces, data, chunks, any_success = _execute_tool_calls(tool_calls, allowed_by_name, messages)
        all_traces.extend(traces)
        analysis_data.update(data)
        rag_chunks.extend(chunks)
        any_success_overall = any_success_overall or any_success

        newly_called = {t["name"] for t in tool_calls if t["name"] in allowed_by_name}
        if not (newly_called - called_tool_names):
            # 이번 iteration에서 LLM이 이전과 완전히 동일한 Tool 집합만 다시 불렀다면
            # (실질적으로 더 진행되지 않음) 추가 iteration을 돌릴 이유가 없어 종료한다.
            called_tool_names |= newly_called
            break
        called_tool_names |= newly_called

        remaining = set(allowed_by_name) - called_tool_names
        if not remaining:
            # 노출된 Tool을 전부 호출했다면 더 추가로 선택할 거리가 없으므로 종료한다.
            break

        # ToolMessage만 돌아가면 LLM이 "할 일이 끝났다"고 오해해 추가 tool_calls를
        # 만들지 않는 경향이 있다(Phase 9 디버깅에서 실제로 관찰). 아직 호출되지
        # 않은 allowed tool 이름을 다음 iteration 직전에 명시적으로 알려준다.
        messages.append(
            HumanMessage(
                content=(
                    "아직 호출하지 않은 Tool이 남아 있습니다: "
                    f"{', '.join(sorted(remaining))}. 질문에 답하기 위해 이 중 필요한 "
                    "Tool이 있다면 추가로 호출하세요. 이미 받은 결과로 충분하다면 아무 "
                    "Tool도 호출하지 마세요."
                )
            )
        )

    if not any_success_overall:
        return None, [], all_traces, {
            "llm_call_count": llm_call_count,
            "first_call_ms": first_call_ms,
            "second_call_ms": second_call_ms,
        }

    analysis_result = None
    if analysis_data:
        analysis_result = AnalysisResult(intent=intent, entities=entities, data=analysis_data)

    llm_call_stats = {
        "llm_call_count": llm_call_count,
        "first_call_ms": first_call_ms,
        "second_call_ms": second_call_ms,
    }
    return analysis_result, rag_chunks, all_traces, llm_call_stats


def format_tool_analysis_result(result: AnalysisResult) -> str:
    """Tool Calling 경로의 AnalysisResult를 텍스트로 변환한다 (format_analysis_result 대응)."""
    if result.error:
        return f"[분석 실패] {result.error}"
    return format_tool_analysis_data(result.data)
