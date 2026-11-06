"""Phase 5 Automatic Evaluators.

Phase 3/4에서 사람이 눈으로 확인한 결과를 반복 가능한 자동 판정으로 바꾼다.
각 evaluator는 tests/evaluation/run_failure_injection.py가 저장하는 결과 레코드
({"case_id", "question", "raised_exception", "agent_response"}) 하나를 받아
EvaluationVerdict를 반환하는 순수 함수다. production 코드(agent/, services/,
rag/)는 호출하지 않고, 이미 실행된 결과만 검사한다 - 이 Phase는 판정 로직만
추가하고 시스템 동작은 수정하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# 계획서 15절의 표준 판정 상태. PASS/FAIL 둘 다 아닌 경우를 명확히 구분한다.
# - PASS: 자동 판정 결과 기대 동작과 일치
# - FAIL: 자동 판정 결과 기대 동작과 불일치 (판정 자체는 신뢰 가능)
# - NOT_EVALUATED: 의미 판단이 필요해 이 evaluator가 판정을 내리지 않음
# - ERROR: evaluator 자신이 실행 중 예외로 판정에 실패함 (대상 시스템의 ERROR가 아님)
VERDICTS = ("PASS", "FAIL", "NOT_EVALUATED", "ERROR")


@dataclass
class EvaluationVerdict:
    case_id: str
    evaluator: str
    verdict: str
    failure_type: str | None = None
    detail: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.verdict not in VERDICTS:
            raise ValueError(f"Invalid verdict {self.verdict!r}, must be one of {VERDICTS}")
