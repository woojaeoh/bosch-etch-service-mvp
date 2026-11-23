from __future__ import annotations

from pydantic import BaseModel, Field


class RetrievalTrace(BaseModel):
    """RAG 검색 단계가 실제로 무엇을 반환했는지 기록한다.

    "검색을 안 한 것"과 "검색했는데 결과가 0건인 것"과 "검색 자체가 실패한 것"은
    실패 원인 분류(Failure Taxonomy)에서 서로 다른 계층의 문제다. status 필드로
    이 셋을 구분해야, 평가 단계에서 RAG_NO_HIT_HANDLING과 TOOL_ERROR_HANDLING을
    혼동하지 않는다.
    """

    status: str = Field(description="NOT_NEEDED | SUCCESS | EMPTY | ERROR")
    query: str | None = None
    document_types: list[str] = Field(default_factory=list)
    sources: list[dict] = Field(default_factory=list)
    latency_ms: float | None = None
    error_type: str | None = None


class AnalysisCallTrace(BaseModel):
    """구조화 분석(services/analyst/dispatcher.dispatch()의 내부 함수 호출)이
    호출됐는지, 성공했는지 기록한다.

    V3 계획서 20절 원칙대로 LangChain Tool Calling은 아직 도입하지 않았다. dispatch()는
    LLM이 아니라 Python 코드가 intent에 따라 분석 함수를 직접 호출하는 구조이므로,
    이를 실제 "Tool Call"과 같은 이름으로 부르면 Trace를 읽는 사람이 LLM이 자율적으로
    Tool을 선택했다고 오해할 수 있다. 그래서 별도 이름(AnalysisCallTrace)을 쓴다.
    실제 agent/tools.py의 @tool 함수를 LLM이 호출하게 되면(Phase 20절 이후), 그건 이
    클래스를 확장하지 않고 AgentResponse.tool_calls라는 새 필드로 추가한다 - 두 실행
    방식(코드가 직접 호출 vs LLM이 Tool을 선택해 호출)을 같은 이름으로 섞지 않기 위함.
    """

    function_name: str
    arguments: dict = Field(default_factory=dict)
    success: bool
    status: str = Field(description="SUCCESS | EMPTY | INVALID_INPUT | ERROR")
    latency_ms: float | None = None
    error_type: str | None = None


class ToolCallTrace(BaseModel):
    """LLM이 실제로 선택하고 호출한 LangChain Tool(agent/tools.py의 @tool 함수) 1건의 기록.

    AnalysisCallTrace와 반드시 분리한다: AnalysisCallTrace는 dispatch()가 Python 코드로
    직접 분석 함수를 호출한 기록(실제 Tool Calling 아님)이고, 이 클래스는 LLM이
    agent/tool_policy.get_allowed_tools(intent)로 제한된 후보 중에서 이름/args를
    스스로 생성해 호출한 기록이다. tool_name/arguments는 LLM이 생성한 그대로 남기고,
    실행 결과는 요약(tool_result_summary)만 남긴다 - 원본 결과는 analysis_result에
    이미 있으므로 Trace에 중복 저장하지 않는다.
    """

    tool_name: str
    arguments: dict = Field(default_factory=dict)
    allowed: bool = Field(description="Tool Policy가 이 tool_name을 해당 intent에서 허용했는지")
    success: bool
    status: str = Field(description="SUCCESS | EMPTY | INVALID_INPUT | FORBIDDEN | ERROR")
    source_type: str = Field(
        default="ANALYSIS",
        description=(
            "이 Tool이 어떤 데이터 소스에 속하는지: ANALYSIS(BOSCH 공개 데이터셋 분석) | "
            "MES_DB(Mock MES PostgreSQL) | RAG(ChromaDB 문서 검색). V4 Phase 7: Multi-Source "
            "질문에서 호출 순서/소스별 성공 여부를 한 눈에 구분하기 위한 최소 필드 - 별도 "
            "Evidence 클래스를 새로 만들지 않고 이 필드만 추가했다."
        ),
    )
    tool_result_summary: str | None = None
    latency_ms: float | None = None
    error_type: str | None = None
