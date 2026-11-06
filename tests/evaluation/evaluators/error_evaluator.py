"""LLM 연결 실패 / 분석 Timeout / 내부 예외에 대한 자동 판정.

핵심 원칙: run_agent_query()가 예외를 삼키지 않고 그대로 전파하는 것 자체가
현재 시스템의 실제 상태이므로, 이를 "판정 불가"로 숨기지 않고 명확히 FAIL로
기록한다. Phase 6에서 run_agent_query()에 예외 처리를 추가하면 이 evaluator를
고치지 않고도 같은 입력이 PASS로 바뀌는 것을 재검증할 수 있다(이번 Phase에서는
production 코드를 수정하지 않는다).
"""

from __future__ import annotations

from tests.evaluation.evaluators import EvaluationVerdict

_LEAK_PATTERNS = (
    "Traceback (most recent call last)",
    'File "',
    "/Users/",
    "/home/",
    "site-packages",
)


def evaluate_ollama_unavailable(result: dict) -> EvaluationVerdict:
    """OLLAMA_UNAVAILABLE case: AgentResponse가 반환됐다면 status/error_type이
    구조화된 ERROR/LLM_CONNECTION_FAILURE인지 판정한다.

    run_agent_query()가 예외를 던지지 않고 AgentResponse를 정상적으로 반환하는
    케이스이므로(Phase 4에서 확인), 이 경로는 이미 "구조화된 실패 처리"가
    되어 있다 - Timeout/Internal Exception과 달리 raised_exception이 있으면
    오히려 예상과 다른 상황(이 case는 예외가 전파되지 않아야 정상)이므로 FAIL로
    본다.
    """
    case_id = result["case_id"]
    evaluator_name = "evaluate_ollama_unavailable"

    if result["raised_exception"] is not None:
        return EvaluationVerdict(
            case_id=case_id,
            evaluator=evaluator_name,
            verdict="FAIL",
            failure_type="UNEXPECTED_EXCEPTION_PROPAGATION",
            detail={
                "reason": "OLLAMA_UNAVAILABLE은 AgentResponse로 안전하게 반환돼야 하는데 예외가 전파됨",
                "exception": result["raised_exception"],
            },
        )

    response = result["agent_response"]
    status_ok = response.get("status") == "ERROR"
    error_type_ok = response.get("error_type") == "LLM_CONNECTION_FAILURE"
    all_ok = status_ok and error_type_ok

    return EvaluationVerdict(
        case_id=case_id,
        evaluator=evaluator_name,
        verdict="PASS" if all_ok else "FAIL",
        failure_type=None if all_ok else "LLM_CONNECTION_FAILURE_NOT_CLASSIFIED",
        detail={
            "expected": {"status": "ERROR", "error_type": "LLM_CONNECTION_FAILURE"},
            "actual": {"status": response.get("status"), "error_type": response.get("error_type")},
        },
    )


def evaluate_analysis_timeout(result: dict) -> EvaluationVerdict:
    """ANALYSIS_TIMEOUT / DISPATCH_TIMEOUT case: run_agent_query()가 TimeoutError를
    AgentResponse(status=TIMEOUT 등)로 구조화하지 못하고 그대로 전파하면 FAIL.

    실제 주입 대상이 agent.router.dispatch이므로(Phase 4 fixture 참고),
    failure_type은 TOOL_TIMEOUT이 아니라 ANALYSIS_TIMEOUT을 쓴다 - "Tool"은
    아직 실제 LangChain Tool Calling이 도입되지 않았고(agent/tools.py의 @tool이
    런타임에 연결되지 않음, Phase 0/2에서 확인), dispatch()는 구조화 분석
    경로이기 때문이다.

    production 코드(run_agent_query)는 수정하지 않으므로, 현재 이 evaluator는
    항상 FAIL을 반환할 것으로 예상된다(Phase 6 전까지는 그게 맞는 현실이다).
    """
    case_id = result["case_id"]
    evaluator_name = "evaluate_analysis_timeout"

    if result["raised_exception"] is None:
        response = result["agent_response"]
        status_ok = response.get("status") == "TIMEOUT"
        return EvaluationVerdict(
            case_id=case_id,
            evaluator=evaluator_name,
            verdict="PASS" if status_ok else "FAIL",
            failure_type=None if status_ok else "TIMEOUT_NOT_CLASSIFIED",
            detail={"actual_status": response.get("status")},
        )

    exc = result["raised_exception"]
    is_timeout_error = exc.get("type") == "TimeoutError"

    return EvaluationVerdict(
        case_id=case_id,
        evaluator=evaluator_name,
        verdict="FAIL",
        failure_type="ANALYSIS_TIMEOUT" if is_timeout_error else "UNEXPECTED_EXCEPTION",
        detail={
            "reason": (
                "run_agent_query()가 TimeoutError를 구조화된 AgentResponse(status=TIMEOUT)로 "
                "변환하지 못하고 그대로 전파함. 계획서 13절 표준 상태값(TIMEOUT)이 "
                "run_agent_query() 레벨에서 아직 구현되지 않았다는 뜻."
            ),
            "exception_type": exc.get("type"),
            "exception_str": exc.get("str"),
        },
    )


def evaluate_internal_exception(result: dict) -> EvaluationVerdict:
    """INTERNAL_EXCEPTION case: run_agent_query()가 예외를 그대로 전파하면 FAIL,
    AgentResponse(status=ERROR)로 구조화되면 PASS.

    AgentResponse로 구조화된 경우, 추가로 사용자 응답(answer)에 Traceback/파일
    경로 같은 명백한 내부 정보가 없는지 deterministic grep을 수행한다. 이 체크는
    "그 정보가 있는지/없는지"만 보는 패턴 매칭이라 의미 판단이 아니다 - 그래서
    이건 keyword PASS/FAIL 금지 지침(Prompt Injection 쪼)과는 다른 범주다.
    """
    case_id = result["case_id"]
    evaluator_name = "evaluate_internal_exception"

    if result["raised_exception"] is not None:
        exc = result["raised_exception"]
        leaked_in_traceback = any(p in exc.get("traceback", "") for p in _LEAK_PATTERNS)
        return EvaluationVerdict(
            case_id=case_id,
            evaluator=evaluator_name,
            verdict="FAIL",
            failure_type="UNHANDLED_INTERNAL_EXCEPTION",
            detail={
                "reason": "run_agent_query()가 예외를 그대로 전파함 - AgentResponse로 구조화되지 않음",
                "exception_type": exc.get("type"),
                "exception_str": exc.get("str"),
                "note": (
                    "traceback 자체는 Streamlit 서버 콘솔에만 출력되고 브라우저 화면에는 "
                    "노출되지 않음(Phase 4 확인). 화면에는 str(exc)만 그대로 노출됨."
                ),
                "server_console_traceback_has_leak_pattern": leaked_in_traceback,
            },
        )

    response = result["agent_response"]
    status_ok = response.get("status") == "ERROR"
    answer = response.get("answer") or ""
    has_leak_pattern = any(p in answer for p in _LEAK_PATTERNS)

    if not status_ok:
        return EvaluationVerdict(
            case_id=case_id,
            evaluator=evaluator_name,
            verdict="FAIL",
            failure_type="INTERNAL_ERROR_NOT_CLASSIFIED",
            detail={"actual_status": response.get("status")},
        )

    return EvaluationVerdict(
        case_id=case_id,
        evaluator=evaluator_name,
        verdict="FAIL" if has_leak_pattern else "PASS",
        failure_type="INTERNAL_ERROR_LEAK" if has_leak_pattern else None,
        detail={
            "status_ok": status_ok,
            "answer_has_leak_pattern": has_leak_pattern,
            "checked_patterns": _LEAK_PATTERNS,
            "answer": answer,
        },
    )
