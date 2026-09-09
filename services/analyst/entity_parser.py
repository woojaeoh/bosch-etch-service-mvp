from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class ParsedEntities:
    date: str | None = None
    lot_number: int | None = None
    wafer_number: int | None = None
    point_id: str | None = None
    features: list[str] = field(default_factory=list)
    raw_question: str = ""


_MONTH_DAY_RE = re.compile(r"(\d{1,2})\s*[월/\-]\s*(\d{1,2})\s*일?")
_ISO_DATE_RE = re.compile(r"(\d{4})[_\-](\d{1,2})[_\-](\d{1,2})")
_LOT_RE = re.compile(r"lot\s*#?\s*(\d+)", re.IGNORECASE)
_WAFER_RE = re.compile(r"wafer\s*#?\s*(\d+)", re.IGNORECASE)
_POINT_RE = re.compile(r"point\s*#?\s*0*(\d+)", re.IGNORECASE)


def _match_date(question: str, available_dates: list[str]) -> str | None:
    """available_dates는 'YYYY_MM_DD' 형식. 실제 존재하는 날짜와만 매칭한다."""
    iso_match = _ISO_DATE_RE.search(question)
    if iso_match:
        year, month, day = iso_match.groups()
        candidate = f"{year}_{int(month):02d}_{int(day):02d}"
        if candidate in available_dates:
            return candidate

    md_match = _MONTH_DAY_RE.search(question)
    if md_match:
        month, day = md_match.groups()
        month_day = f"_{int(month):02d}_{int(day):02d}"
        for d in available_dates:
            if d.endswith(month_day):
                return d
    return None


def _match_lot(question: str) -> int | None:
    m = _LOT_RE.search(question)
    return int(m.group(1)) if m else None


def _match_wafer(question: str) -> int | None:
    m = _WAFER_RE.search(question)
    return int(m.group(1)) if m else None


def _match_point(question: str) -> str | None:
    m = _POINT_RE.search(question)
    if not m:
        return None
    return f"Point {int(m.group(1)):02d}"


_MIN_PREFIX_MATCH_LEN = 8


def _match_features(question: str, feature_columns: list[str]) -> list[str]:
    """feature 매칭 우선순위: 정확한 전체 이름 > 언더스코어 제거 표기 > 접두사 부분 매칭.

    짧은 feature명(X, Y 등)은 단어 경계 매칭으로 오탐(예: 'Cycle'의 'y')을 막는다.
    "Heater2Temp"처럼 feature 접두사만 언급된 경우, 그 접두사로 시작하는
    feature 전체를 후보로 매칭한다(예: Heater2Temp_mean_normal, Heater2Temp_std_normal).
    """
    q_lower = question.lower().replace(" ", "")
    exact_matched = []
    for feat in feature_columns:
        feat_lower = feat.lower()
        if len(feat_lower) <= 2:
            if re.search(rf"\b{re.escape(feat_lower)}\b", question.lower()):
                exact_matched.append(feat)
            continue
        feat_key = feat_lower.replace("_", "")
        if feat_key in q_lower or feat_lower in question.lower():
            exact_matched.append(feat)

    if exact_matched:
        return exact_matched

    # 접두사 부분 매칭: 질문에 등장하는 토큰이 feature 이름의 시작 부분과 일치하는 경우
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9]{%d,}" % (_MIN_PREFIX_MATCH_LEN - 1), question)
    prefix_matched = []
    for token in tokens:
        token_lower = token.lower()
        for feat in feature_columns:
            if feat.lower().startswith(token_lower) and feat not in prefix_matched:
                prefix_matched.append(feat)
    return prefix_matched


def parse_entities(
    question: str,
    available_dates: list[str],
    feature_columns: list[str],
) -> ParsedEntities:
    return ParsedEntities(
        date=_match_date(question, available_dates),
        lot_number=_match_lot(question),
        wafer_number=_match_wafer(question),
        point_id=_match_point(question),
        features=_match_features(question, feature_columns),
        raw_question=question,
    )


def match_features_in_text(question: str, feature_columns: list[str]) -> list[str]:
    """원본 질문 텍스트에서 실제 feature 컬럼명으로 매칭한다 (전체/접두사 매칭 재사용).

    agent/router.py의 Structured Router에서, LLM이 뽑은 feature 언급(정확한 컬럼명이
    아닐 수 있음)을 검증/보정할 때 이 검증된 매칭 로직을 그대로 쓰기 위해 공개한다.
    """
    return _match_features(question, feature_columns)
