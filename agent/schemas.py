from __future__ import annotations

from pydantic import BaseModel, Field

from agent.tracing import AnalysisCallTrace, RetrievalTrace, ToolCallTrace
from services.analyst.intent_router import Intent


class ParsedQuery(BaseModel):
    """LangChain Structured Router의 목표 출력 스키마.

    기존 services/analyst/entity_parser.ParsedEntities와 필드를 맞추되,
    LLM structured output 파싱에 쓰이므로 pydantic BaseModel로 정의한다.
    Day 3(Structured Router 도입)에서 이 스키마로 client.messages.parse 유사 구조를 사용한다.
    """

    intent: Intent = Field(description="질문의 의도 분류")
    date: str | None = Field(default=None, description="YYYY_MM_DD 형식 날짜, 없으면 null")
    lot: int | None = Field(
        default=None,
        description=(
            "질문에 'Lot 7', 'lot 7'처럼 숫자로 언급된 Lot 번호를 정수로 추출(예: 7). "
            "MES_LOOKUP intent에서는 이 필드가 반드시 채워져야 한다. 없으면 null."
        ),
    )
    wafer: int | None = Field(default=None, description="Wafer 번호, 없으면 null")
    point: str | None = Field(default=None, description="'Point 03'과 같은 형식, 없으면 null")
    features: list[str] = Field(default_factory=list, description="언급된 process feature 이름 목록")
    equipment_id: str | None = Field(default=None, description="설비 ID, 없으면 null")
    recipe_id: str | None = Field(default=None, description="Recipe ID, 없으면 null")
    needs_rag: bool = Field(default=False, description="지식/문서 검색이 필요한지 여부")
    needs_mes: bool = Field(
        default=False,
        description=(
            "Mock MES DB(장비/Recipe/설비 이벤트/수율) 조회가 함께 필요한지 여부. "
            "V4 Phase 7: 질문이 BOSCH 분석/RAG와 MES 정보를 동시에 요구하면 true로 "
            "설정한다(예: 'Lot 7 수율이 낮은데 Point 3 변화도 같이 봐줘'). MES_LOOKUP "
            "intent에서는 이 필드가 항상 true로 취급된다."
        ),
    )


class AgentResponse(BaseModel):
    """run_agent_query()의 공개 반환 타입. Streamlit과 Evaluation이 동일하게 사용한다.

    V3 Phase 2 범위: 한 요청이 거친 전체 경로(Routing -> Validation -> Fallback ->
    구조화 분석/RAG -> Answer Generation)를 request_id로 묶어 추적 가능하게 만든다.
    "어디서 실패했는지"를 사람이 answer 문자열을 읽지 않고도 구조화된 필드만 보고
    판단할 수 있어야 한다는 계획서 1절 원칙에 따른 것이다.

    Phase 1의 analysis_result(dict)/sources(list)는 UI가 그대로 쓰므로 유지하고,
    analysis_calls/retrieval/measurements/timings/request_id를 추가했다.

    analysis_calls는 dispatch() 기반 구조화 분석 경로의 사후 추론 기록이며, 실제
    LangChain Tool Calling이 아니다 (agent/tracing.AnalysisCallTrace 설명 참고).
    실제 LLM Tool Calling이 도입되면 그건 별도의 tool_calls 필드로 추가하고 이
    필드와 섞지 않는다.
    """

    request_id: str = Field(description="요청 1건을 식별하는 UUID. 로그/Trace를 같은 요청으로 묶는 키")
    question: str
    answer: str = ""

    intent: str | None = None
    entities: dict = Field(default_factory=dict)

    routing_source: str | None = None
    fallback_reason: str | None = None

    analysis_calls: list[AnalysisCallTrace] = Field(
        default_factory=list,
        description=(
            "dispatch()가 호출한 구조화 분석 함수의 성공/실패 기록 (실제 Tool Calling 아님). "
            "V4 Phase 2부터는 정상 경로에서 Actual Tool Calling이 성공하면 비어 있고, "
            "Tool Calling이 실패해 dispatch() legacy fallback으로 넘어간 경우에만 채워진다."
        ),
    )
    tool_calls: list[ToolCallTrace] = Field(
        default_factory=list,
        description=(
            "LLM이 Tool Policy로 제한된 후보 중 실제로 선택/호출한 LangChain Tool 기록. "
            "V4 Phase 7: ToolCallTrace.source_type(ANALYSIS|MES_DB|RAG)이 이 리스트를 "
            "그대로 Multi-Source Evidence로 쓸 수 있게 한다 - 별도 Evidence 클래스를 "
            "새로 만들지 않고, 이미 존재하는 tool_name/arguments/status/latency_ms에 "
            "source_type만 추가해 과도한 설계를 피했다."
        ),
    )
    retrieval: RetrievalTrace | None = Field(
        default=None, description="RAG 검색을 시도했다면 그 결과(NOT_NEEDED면 None)"
    )

    analysis_result: dict = Field(default_factory=dict)
    sources: list[dict] = Field(default_factory=list)
    measurements: dict = Field(
        default_factory=dict, description="최종 답변 수치 검증(Numeric Consistency)에 쓸 구조화 실측값"
    )

    status: str = "SUCCESS"
    error_type: str | None = None

    timings: dict = Field(
        default_factory=dict,
        description=(
            "structured_path_ms(Structured Router 호출+Validation+Fallback+dispatch 전체)/"
            "retrieval_ms/generation_ms/total_ms 등 단계별 소요 시간(ms)"
        ),
    )
