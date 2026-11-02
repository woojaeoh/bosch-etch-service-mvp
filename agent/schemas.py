from __future__ import annotations

from pydantic import BaseModel, Field

from services.analyst.intent_router import Intent


class ParsedQuery(BaseModel):
    """LangChain Structured Router의 목표 출력 스키마.

    기존 services/analyst/entity_parser.ParsedEntities와 필드를 맞추되,
    LLM structured output 파싱에 쓰이므로 pydantic BaseModel로 정의한다.
    Day 3(Structured Router 도입)에서 이 스키마로 client.messages.parse 유사 구조를 사용한다.
    """

    intent: Intent = Field(description="질문의 의도 분류")
    date: str | None = Field(default=None, description="YYYY_MM_DD 형식 날짜, 없으면 null")
    lot: int | None = Field(default=None, description="Lot 번호, 없으면 null")
    wafer: int | None = Field(default=None, description="Wafer 번호, 없으면 null")
    point: str | None = Field(default=None, description="'Point 03'과 같은 형식, 없으면 null")
    features: list[str] = Field(default_factory=list, description="언급된 process feature 이름 목록")
    equipment_id: str | None = Field(default=None, description="설비 ID, 없으면 null")
    recipe_id: str | None = Field(default=None, description="Recipe ID, 없으면 null")
    needs_rag: bool = Field(default=False, description="지식/문서 검색이 필요한지 여부")


class AgentResponse(BaseModel):
    """run_agent_query()의 공개 반환 타입. Streamlit과 Evaluation이 동일하게 사용한다.

    V3 Phase 1 범위: Structured Router -> Validation -> Rule Fallback -> dispatch까지의
    결과를 하나의 구조로 감싼다. Trace(request_id, 단계별 latency 등)는 Phase 2에서 확장한다.
    """

    question: str
    answer: str = ""

    intent: str | None = None
    entities: dict = Field(default_factory=dict)

    routing_source: str | None = None
    fallback_reason: str | None = None

    analysis_result: dict = Field(default_factory=dict)
    sources: list[dict] = Field(default_factory=list)

    status: str = "success"
    error_type: str | None = None
