"""Day 3 Structured Router 평가 스크립트.

tests/evaluation_questions.json의 30개 질문에 대해 agent.router.route_question_structured()를
돌려 intent 정확도 / entity 정확도 / fallback 비율을 측정하고 결과를 기록한다.

pytest로도, 단독 스크립트로도 실행 가능:
    source venv/bin/activate
    python tests/test_router.py
    pytest tests/test_router.py -s
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.context import get_analysis_context  # noqa: E402
from agent.llm import get_llm  # noqa: E402
from agent.router import route_question_structured  # noqa: E402

EVAL_SET_PATH = Path(__file__).resolve().parent / "evaluation_questions.json"
RESULT_LOG_PATH = Path(__file__).resolve().parent / "router_eval_result.json"


def load_eval_set() -> list[dict]:
    return json.loads(EVAL_SET_PATH.read_text(encoding="utf-8"))


def run_evaluation() -> dict:
    ctx = get_analysis_context()
    llm = get_llm()
    cases = load_eval_set()

    rows = []
    for case in cases:
        result, trace = route_question_structured(case["question"], ctx, llm)

        intent_correct = result.intent.value == case["expected_intent"]

        entity_correct = True
        if "expected_date" in case and case["expected_date"] is not None:
            entity_correct &= result.entities.date == case["expected_date"]
        if "expected_point" in case and case["expected_point"] is not None:
            entity_correct &= result.entities.point_id == case["expected_point"]
        if "expected_features" in case:
            entity_correct &= set(case["expected_features"]).issubset(set(result.entities.features))
        if "expected_needs_rag" in case:
            entity_correct &= result.needs_rag == case["expected_needs_rag"]

        rows.append(
            {
                "id": case["id"],
                "question": case["question"],
                "expected_intent": case["expected_intent"],
                "actual_intent": result.intent.value,
                "intent_correct": intent_correct,
                "entity_correct": entity_correct,
                "used_structured_router": trace.used_structured_router,
                "fallback_reason": trace.fallback_reason,
            }
        )

    n = len(rows)
    intent_acc = sum(r["intent_correct"] for r in rows) / n
    entity_acc = sum(r["entity_correct"] for r in rows) / n
    fallback_rate = sum(not r["used_structured_router"] for r in rows) / n

    summary = {
        "n_cases": n,
        "intent_accuracy": intent_acc,
        "entity_accuracy": entity_acc,
        "fallback_rate": fallback_rate,
        "rows": rows,
    }
    RESULT_LOG_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def test_structured_router_evaluation():
    """pytest 진입점: 평가를 실행하고 최소 정확도 기준을 확인한다.

    fallback이 발생해도 실패로 보지 않는다 - fallback은 설계된 안전장치이며,
    fallback 시에도 rule router가 최종적으로 올바른 결과를 내면 정상이다.
    """
    summary = run_evaluation()
    print(
        f"\nintent_accuracy={summary['intent_accuracy']:.2%} "
        f"entity_accuracy={summary['entity_accuracy']:.2%} "
        f"fallback_rate={summary['fallback_rate']:.2%}"
    )
    assert summary["intent_accuracy"] >= 0.7, "intent 정확도가 70% 미만입니다"


if __name__ == "__main__":
    summary = run_evaluation()
    print(f"n_cases={summary['n_cases']}")
    print(f"intent_accuracy={summary['intent_accuracy']:.2%}")
    print(f"entity_accuracy={summary['entity_accuracy']:.2%}")
    print(f"fallback_rate={summary['fallback_rate']:.2%}")
    print(f"\n결과 저장: {RESULT_LOG_PATH}")

    failures = [r for r in summary["rows"] if not r["intent_correct"]]
    if failures:
        print("\n--- intent 오분류 ---")
        for f in failures:
            print(
                f"  [{f['id']}] {f['question']!r} "
                f"expected={f['expected_intent']} actual={f['actual_intent']} "
                f"fallback={f['fallback_reason']}"
            )
