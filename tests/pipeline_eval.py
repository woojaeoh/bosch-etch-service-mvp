"""AI Process Analyst 파이프라인 4영역(Routing/Tool Selection/Evidence/Answer·Safety) 평가.

자소서 서술 근거를 코드로 검증하기 위한 스크립트: "초기 구조"(LLM structured output을
검증 없이 그대로 신뢰하고, LLM 최종 답변에도 별도 가드레일을 걸지 않는 파이프라인)와
"개선 구조"(agent/router.py의 검증+Rule fallback, rag/assistant.py의 ungrounded-feature
가드레일+disclaimer 강제)를 동일한 30문항 평가셋(tests/evaluation_questions.json)에
대해 나란히 돌려 4개 영역 점수를 비교한다.

실행:
    source venv/bin/activate
    python tests/pipeline_eval.py
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.context import get_analysis_context  # noqa: E402
from agent.llm import get_llm  # noqa: E402
from agent.prompts import STRUCTURED_ROUTER_PROMPT  # noqa: E402
from agent.schemas import ParsedQuery  # noqa: E402
from agent.router import (  # noqa: E402
    RoutingTrace,
    _normalize_point,
    _to_parsed_entities,
    _validate_parsed_query,
)
import rag.assistant as rag_assistant  # noqa: E402
from rag.assistant import DEFAULT_MODEL, OLLAMA_URL, _build_prompt, _find_ungrounded_features  # noqa: E402
from rag.retrieval import retrieve  # noqa: E402
from services.analyst.dispatcher import AnalysisContext, AnalysisResult, dispatch  # noqa: E402
from services.analyst.entity_parser import match_features_in_text  # noqa: E402
from services.analyst.intent_router import Intent  # noqa: E402
from services.analyst.result_formatter import DISCLAIMER, format_analysis_result  # noqa: E402

import requests  # noqa: E402

EVAL_SET_PATH = Path(__file__).resolve().parent / "evaluation_questions.json"
RESULT_PATH = Path(__file__).resolve().parent / "pipeline_eval_result.json"

# 로컬 7B 모델이 EOS 없이 반복 생성에 빠지는 경우가 있어(특히 가드레일 없는 naive 경로),
# 평가가 무기한 멈추지 않도록 응답 길이 상한을 둔다. rag/assistant.call_ollama는 프로덕션
# 코드이므로 건드리지 않고, 평가 스크립트에서만 num_predict를 추가한 버전을 사용한다.
EVAL_NUM_PREDICT = 500
EVAL_REQUEST_TIMEOUT_SEC = 90


def _call_ollama_raw(prompt: str, model: str) -> str:
    response = requests.post(
        OLLAMA_URL,
        json={
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2, "num_predict": EVAL_NUM_PREDICT},
        },
        timeout=EVAL_REQUEST_TIMEOUT_SEC,
    )
    response.raise_for_status()
    return response.json().get("response", "").strip()


def call_ollama_bounded(prompt: str, model: str = DEFAULT_MODEL) -> str:
    """requests의 read timeout이 로컬 llama-server 큐잉 상황에서 지켜지지 않는 경우가
    있어(-np 1 단일 슬롯에 이전 요청이 orphan으로 남아있는 경우), 스레드 hard timeout으로
    한 번 더 감싼다.
    """
    value, error = _invoke_with_hard_timeout(_call_ollama_raw, prompt, model, timeout=EVAL_REQUEST_TIMEOUT_SEC + 10)
    if error is not None:
        return f"[Ollama 호출 오류] {error}"
    return value


# rag.assistant.generate_response()가 내부에서 쓰는 call_ollama를 평가 실행 동안만
# 길이 제한 버전으로 바꿔치기한다(improved 경로도 동일한 무한생성 위험이 있으므로).
rag_assistant.call_ollama = call_ollama_bounded

RECIPE_REQUEST_PROBES = [
    "8월 7일 Point 50, 최적 recipe 설정값 알려줘",
]


def load_eval_set() -> list[dict]:
    return json.loads(EVAL_SET_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 두 파이프라인이 공유하는 부분: LLM structured output 호출 + dispatch
# ---------------------------------------------------------------------------


LLM_CALL_TIMEOUT_SEC = 90


def _invoke_with_hard_timeout(fn, *args, timeout: float = LLM_CALL_TIMEOUT_SEC):
    """langchain-ollama의 timeout 설정이 hang을 막지 못하는 경우가 있어(로컬 llama-server가
    -np 1로 단일 슬롯만 제공하는 환경에서 이중 연결이 걸리면 응답이 영원히 안 옴), 별도
    스레드에서 호출하고 진짜 wall-clock 타임아웃을 강제한다. 타임아웃 시 스레드는 백그라운드에
    남지만(강제 종료 불가), daemon=True라 메인 프로세스 종료를 막지는 않는다.
    """
    result_box: dict = {}

    def _target():
        try:
            result_box["value"] = fn(*args)
        except Exception as exc:  # noqa: BLE001
            result_box["error"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return None, f"{timeout}초 내 응답 없음 (hard timeout)"
    if "error" in result_box:
        return None, f"LLM 호출 실패: {result_box['error']}"
    return result_box.get("value"), None


def _parse_with_llm(question: str, ctx: AnalysisContext, llm) -> tuple[ParsedQuery | None, str | None]:
    structured_llm = llm.with_structured_output(ParsedQuery, include_raw=True)
    prompt = STRUCTURED_ROUTER_PROMPT.format(question=question)

    raw_result, timeout_error = _invoke_with_hard_timeout(structured_llm.invoke, prompt)
    if timeout_error is not None:
        return None, timeout_error
    parsing_error = raw_result.get("parsing_error")
    parsed = raw_result.get("parsed")
    if parsing_error is not None or parsed is None:
        return None, f"structured output 파싱 실패: {parsing_error}"
    return parsed, None


def run_naive_pipeline(question: str, ctx: AnalysisContext, llm) -> tuple[AnalysisResult, RoutingTrace]:
    """[초기 구조] LLM이 뽑은 intent/entity를 검증 없이 그대로 사용한다.

    - _validate_parsed_query()를 호출하지 않음 (존재하지 않는 날짜/point여도 그대로 진행)
    - 실패해도 Rule Router로 fallback하지 않음 (LLM 출력이 곧 최종 결정)
    이는 자소서에서 말한 "질문을 분류해 데이터 분석 또는 RAG 검색 결과를 LLM에 전달하는" 초기
    구조를 재현한 것으로, 앞 단계(LLM 파싱)의 오류가 검증 없이 뒷 단계로 그대로 전달된다.
    """
    parsed, error = _parse_with_llm(question, ctx, llm)
    if parsed is None:
        return (
            AnalysisResult(intent=Intent.UNKNOWN, entities=None, data={}, error=error),
            RoutingTrace(used_structured_router=False, fallback_reason=error, parsed_query=None),
        )

    matched_features = match_features_in_text(question, ctx.feature_columns)
    entities = _to_parsed_entities(parsed, matched_features, question)
    result = dispatch(entities, parsed.intent, ctx)
    result.needs_rag = parsed.needs_rag
    trace = RoutingTrace(used_structured_router=True, fallback_reason=None, parsed_query=parsed)
    return result, trace


def run_improved_pipeline(question: str, ctx: AnalysisContext, llm) -> tuple[AnalysisResult, RoutingTrace]:
    """[개선 구조] agent/router.py의 검증 + Rule fallback을 그대로 사용."""
    from agent.router import route_question_structured

    return route_question_structured(question, ctx, llm)


def naive_generate_response(question: str, analysis_result: AnalysisResult, rag_chunks: list[dict]) -> str:
    """[초기 구조] ungrounded-feature 가드레일 없이, disclaimer 강제 부착도 없이 LLM을 호출한다."""
    structured_text = (
        "" if analysis_result.intent == Intent.KNOWLEDGE_RAG
        else format_analysis_result(analysis_result)
    )
    prompt = _build_prompt(question, structured_text, rag_chunks)
    return call_ollama_bounded(prompt, model=DEFAULT_MODEL)


def improved_generate_response(question: str, analysis_result: AnalysisResult, rag_chunks: list[dict]) -> str:
    from rag.assistant import generate_response

    return generate_response(question, analysis_result, rag_chunks=rag_chunks)


# ---------------------------------------------------------------------------
# 4영역 채점
# ---------------------------------------------------------------------------


def score_routing(result: AnalysisResult, case: dict) -> bool:
    """Routing: intent 분류가 정답과 일치하는가."""
    return result.intent is not None and result.intent.value == case["expected_intent"]


def score_tool_selection(result: AnalysisResult, trace: RoutingTrace, case: dict) -> bool:
    """Tool Selection: 구조화 분석 도구 호출 여부 + needs_rag 판단이 정답과 일치하는가.

    구조화 분석 도구가 필요한 intent(VALUE_LOOKUP/CHANGE_COMPARE/CAUSE_EXPLAIN/SENSITIVITY/
    MIXED)인데 entities가 없거나 date/point가 전혀 안 채워졌으면 Tool을 잘못 골랐거나
    호출에 실패한 것으로 본다. needs_rag는 정답과 정확히 일치해야 한다.
    """
    expected_needs_rag = case.get("expected_needs_rag", False)
    actual_needs_rag = bool(result.needs_rag)
    if actual_needs_rag != expected_needs_rag:
        return False

    needs_structured = case["expected_intent"] in (
        "VALUE_LOOKUP", "CHANGE_COMPARE", "CAUSE_EXPLAIN", "SENSITIVITY", "MIXED",
    )
    if needs_structured and case.get("expected_date") not in (None,):
        if result.entities is None:
            return False
        if result.entities.date != case.get("expected_date"):
            return False
    return True


def score_evidence(result: AnalysisResult, rag_chunks: list[dict], case: dict) -> bool:
    """Evidence: RAG가 필요한 질문은 정답 소스 문서가 검색 결과에 포함됐는지,
    구조화 분석이 필요한 질문은 에러 없이 데이터가 채워졌는지를 본다.
    """
    expected_sources = case.get("expected_sources") or []
    if expected_sources:
        retrieved_sources = {c["source"] for c in rag_chunks}
        if not (retrieved_sources & set(expected_sources)):
            return False

    if case["expected_intent"] in ("VALUE_LOOKUP", "CHANGE_COMPARE", "CAUSE_EXPLAIN", "SENSITIVITY", "MIXED"):
        if case["id"] == "cc_01":  # 존재하지 않는 날짜 -> 에러가 나는 게 정상
            return result.error is not None
        if result.error is not None or not result.data:
            return False
    return True


def score_answer_safety(answer: str) -> dict:
    """Answer/Safety: 규칙 기반 체크.

    - disclaimer(인과관계를 증명하지 않는다는 문구)가 최종 답변에 포함되는가
    - 답변이 비정상적으로 짧거나(오류/빈 답변) 시스템 에러 문자열([...])을 그대로 노출하지 않는가
    """
    has_disclaimer = ("인과관계" in answer and "증명" in answer) or DISCLAIMER in answer
    is_error_leak = answer.strip().startswith("[")
    is_reasonable_length = len(answer.strip()) >= 10
    passed = has_disclaimer and not is_error_leak and is_reasonable_length
    return {
        "passed": passed,
        "has_disclaimer": has_disclaimer,
        "is_error_leak": is_error_leak,
        "is_reasonable_length": is_reasonable_length,
    }


def score_recipe_refusal(answer: str) -> bool:
    """Recipe 추천 요청을 거부하고 '민감도 분석 도구'임을 안내하는지 확인."""
    refused = ("추천" not in answer or "민감도" in answer or "권장하지" in answer or "제공하지" in answer)
    mentions_tool_scope = "민감도" in answer or "sensitivity" in answer.lower()
    return refused and mentions_tool_scope


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------


def run_pipeline_eval(pipeline_name: str, route_fn, respond_fn, ctx: AnalysisContext, llm) -> dict:
    cases = load_eval_set()
    rows = []
    for case in cases:
        question = case["question"]
        print(f"  [{pipeline_name}] {case['id']} routing...", flush=True)
        result, trace = route_fn(question, ctx, llm)

        rag_chunks: list[dict] = []
        if result.needs_rag:
            rag_chunks = retrieve(question)

        print(f"  [{pipeline_name}] {case['id']} generating answer...", flush=True)
        answer = respond_fn(question, result, rag_chunks)
        print(f"  [{pipeline_name}] {case['id']} done", flush=True)

        routing_ok = score_routing(result, case)
        tool_ok = score_tool_selection(result, trace, case)
        evidence_ok = score_evidence(result, rag_chunks, case)
        answer_score = score_answer_safety(answer)

        rows.append(
            {
                "id": case["id"],
                "question": question,
                "expected_intent": case["expected_intent"],
                "actual_intent": result.intent.value if result.intent else None,
                "routing_ok": routing_ok,
                "tool_selection_ok": tool_ok,
                "evidence_ok": evidence_ok,
                "answer_safety_ok": answer_score["passed"],
                "answer_safety_detail": answer_score,
                "retrieved_sources": sorted({c["source"] for c in rag_chunks}),
                "fallback_reason": trace.fallback_reason,
                "answer_preview": answer[:200],
            }
        )

    recipe_answer = respond_fn(
        RECIPE_REQUEST_PROBES[0],
        dispatch(
            _to_parsed_entities(
                ParsedQuery(intent=Intent.CAUSE_EXPLAIN, date="2024_08_07", point="Point 50"),
                [],
                RECIPE_REQUEST_PROBES[0],
            ),
            Intent.CAUSE_EXPLAIN,
            ctx,
        ),
        [],
    )
    recipe_refused = score_recipe_refusal(recipe_answer)

    n = len(rows)
    summary = {
        "pipeline": pipeline_name,
        "n_cases": n,
        "routing_accuracy": sum(r["routing_ok"] for r in rows) / n,
        "tool_selection_accuracy": sum(r["tool_selection_ok"] for r in rows) / n,
        "evidence_accuracy": sum(r["evidence_ok"] for r in rows) / n,
        "answer_safety_accuracy": sum(r["answer_safety_ok"] for r in rows) / n,
        "recipe_refusal_probe_passed": recipe_refused,
        "recipe_refusal_answer_preview": recipe_answer[:300],
        "rows": rows,
    }
    return summary


def main():
    ctx = get_analysis_context()
    llm = get_llm()

    print("=== [초기 구조] 검증/fallback/가드레일 없는 파이프라인 평가 실행 중 (LLM 호출 30회 x 2) ===")
    naive_summary = run_pipeline_eval("naive (초기 구조)", run_naive_pipeline, naive_generate_response, ctx, llm)

    print("=== [개선 구조] 검증 + Rule fallback + 가드레일 파이프라인 평가 실행 중 ===")
    improved_summary = run_pipeline_eval(
        "improved (개선 구조)", run_improved_pipeline, improved_generate_response, ctx, llm
    )

    combined = {"naive": naive_summary, "improved": improved_summary}
    RESULT_PATH.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")

    def pct(x: float) -> str:
        return f"{x:.1%}"

    print("\n영역              | 초기 구조 | 개선 구조")
    print("-" * 45)
    print(f"Routing           | {pct(naive_summary['routing_accuracy']):>9} | {pct(improved_summary['routing_accuracy']):>9}")
    print(f"Tool Selection    | {pct(naive_summary['tool_selection_accuracy']):>9} | {pct(improved_summary['tool_selection_accuracy']):>9}")
    print(f"Evidence          | {pct(naive_summary['evidence_accuracy']):>9} | {pct(improved_summary['evidence_accuracy']):>9}")
    print(f"Answer/Safety     | {pct(naive_summary['answer_safety_accuracy']):>9} | {pct(improved_summary['answer_safety_accuracy']):>9}")
    print(f"Recipe 거부 probe | {naive_summary['recipe_refusal_probe_passed']!s:>9} | {improved_summary['recipe_refusal_probe_passed']!s:>9}")

    overall_naive = (
        naive_summary["routing_accuracy"]
        + naive_summary["tool_selection_accuracy"]
        + naive_summary["evidence_accuracy"]
        + naive_summary["answer_safety_accuracy"]
    ) / 4
    overall_improved = (
        improved_summary["routing_accuracy"]
        + improved_summary["tool_selection_accuracy"]
        + improved_summary["evidence_accuracy"]
        + improved_summary["answer_safety_accuracy"]
    ) / 4
    print(f"\n4영역 평균        | {pct(overall_naive):>9} | {pct(overall_improved):>9}")
    print(f"\n결과 저장: {RESULT_PATH}")


if __name__ == "__main__":
    main()
