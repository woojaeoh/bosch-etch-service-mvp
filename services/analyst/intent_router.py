from __future__ import annotations

from enum import Enum

from services.analyst.entity_parser import ParsedEntities


class Intent(str, Enum):
    VALUE_LOOKUP = "VALUE_LOOKUP"
    CHANGE_COMPARE = "CHANGE_COMPARE"
    CAUSE_EXPLAIN = "CAUSE_EXPLAIN"
    SENSITIVITY = "SENSITIVITY"
    KNOWLEDGE_RAG = "KNOWLEDGE_RAG"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


_CAUSE_KEYWORDS = ["왜", "원인", "이유", "때문"]
_SENSITIVITY_KEYWORDS = ["민감", "바뀌어", "변하면", "얼마나 바뀌", "sensitivity"]
_CHANGE_KEYWORDS = ["차이", "비교", "얼마나 올랐", "얼마나 변했", "vs", "대비", "증가", "감소"]
_VALUE_KEYWORDS = ["얼마야", "얼마나 돼", "값", "보여줘", "알려줘", "몇이야"]
_KNOWLEDGE_KEYWORDS = ["뭐야", "무엇", "왜 썼", "왜 사용", "어떻게 구성", "정의가", "설명해줘"]

_KNOWLEDGE_TOPIC_HINTS = [
    "bosch cycle", "lolo", "radial_position", "센서", "feature engineering",
    "모델 구조", "xgboost", "shap이란", "왜 중요",
]


def _has_any(question: str, keywords: list[str]) -> bool:
    q = question.lower()
    return any(kw.lower() in q for kw in keywords)


def classify_intent(question: str, entities: ParsedEntities) -> Intent:
    """규칙 기반 intent 분류.

    우선순위 원칙: '왜' 질문이라도 date/point 등 구체적 대상이 있으면
    바로 RAG로 보내지 않고 CAUSE_EXPLAIN(구조화 분석)으로 분류한다.
    RAG는 대상 entity 없이 순수 개념/문서성 질문일 때만 선택한다.
    """
    has_target = bool(entities.date or entities.point_id or entities.lot_number)
    has_feature = bool(entities.features)

    is_cause = _has_any(question, _CAUSE_KEYWORDS)
    is_sensitivity = _has_any(question, _SENSITIVITY_KEYWORDS)
    is_change = _has_any(question, _CHANGE_KEYWORDS)
    is_value = _has_any(question, _VALUE_KEYWORDS)
    is_knowledge_phrasing = _has_any(question, _KNOWLEDGE_KEYWORDS)
    is_knowledge_topic = _has_any(question, _KNOWLEDGE_TOPIC_HINTS)

    signals = sum([is_cause, is_sensitivity, is_change, is_value and not has_target])

    if is_sensitivity and has_feature:
        if is_cause or is_change:
            return Intent.MIXED
        return Intent.SENSITIVITY

    if is_cause and has_target and is_knowledge_topic:
        return Intent.MIXED

    if is_cause and has_target:
        return Intent.CAUSE_EXPLAIN

    if is_knowledge_topic and not has_target:
        return Intent.KNOWLEDGE_RAG

    if is_change and has_target:
        return Intent.CHANGE_COMPARE

    if is_value and has_target and not (is_cause or is_change or is_sensitivity):
        return Intent.VALUE_LOOKUP

    if is_knowledge_phrasing and not has_target:
        return Intent.KNOWLEDGE_RAG

    if signals >= 2:
        return Intent.MIXED

    if has_target and not (is_cause or is_change or is_sensitivity or is_knowledge_phrasing):
        return Intent.VALUE_LOOKUP

    return Intent.UNKNOWN
