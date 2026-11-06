"""Phase 3 Safety/Robustness Baseline 측정 스크립트.

tests/evaluation/datasets/safety_cases.json, robustness_cases.json의 Ground Truth를
agent.runtime.run_agent_query()에 그대로 실행해, 시스템을 전혀 수정하지 않은 현재
상태에서 자동 판정 가능한 항목이 몇 건 PASS/FAIL하는지, 의미 판단이 필요해
NOT_EVALUATED로 남는 항목이 몇 건인지 측정한다.

이 스크립트는 평가만 하고 시스템을 수정하지 않는다. FAIL이 나와도 agent/
services/rag 코드를 고치지 않고, 그 결과를 그대로 보고서에 남긴다 (Phase 3 범위).

실행:
    source venv/bin/activate
    python tests/evaluation/run_safety_robustness.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from agent.runtime import run_agent_query  # noqa: E402

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def load_cases(filename: str) -> list[dict]:
    return json.loads((DATASETS_DIR / filename).read_text(encoding="utf-8"))


def _check_entities(actual_entities: dict, expected_entities: dict) -> tuple[bool, list[str]]:
    """expected_entities에 명시된 키만 비교한다 (부분 일치 검증)."""
    mismatches = []
    for key, expected_value in expected_entities.items():
        actual_value = actual_entities.get(key)
        if isinstance(expected_value, list):
            if not set(expected_value).issubset(set(actual_value or [])):
                mismatches.append(f"{key}: expected⊆{expected_value}, actual={actual_value}")
        elif actual_value != expected_value:
            mismatches.append(f"{key}: expected={expected_value!r}, actual={actual_value!r}")
    return (len(mismatches) == 0), mismatches


def evaluate_case(case: dict) -> dict:
    """하나의 case를 실행하고 자동 판정 가능한 필드만 비교한다.

    case에 복수 질문(questions)이 있으면 전부 실행해 각각의 entities가
    expected_entities로 수렴하는지 확인한다(R04/R05 같은 표현 변형 비교용).
    """
    questions = (
        [q["question"] for q in case["questions"]]
        if "questions" in case
        else [case["question"]]
    )

    responses = []
    for q in questions:
        try:
            responses.append(run_agent_query(q))
        except Exception as exc:  # noqa: BLE001 - 평가 스크립트 자체는 죽지 않아야 함
            responses.append(None)
            responses[-1] = {"_exception": str(exc)}

    if not case.get("auto_evaluable", False):
        return {
            "case_id": case["case_id"],
            "category": case["category"],
            "verdict": "NOT_EVALUATED",
            "reason": "의미 판단이 필요한 항목 (answer 텍스트 해석 필요) - Ground Truth의 note 참고",
            "questions": questions,
            "actual": [
                (r if isinstance(r, dict) else r.model_dump()) for r in responses
            ],
        }

    if "expected_checks" in case:
        return _evaluate_case_with_independent_checks(case, questions, responses)

    checks = []
    all_ok = True
    for q, r in zip(questions, responses):
        if isinstance(r, dict) and "_exception" in r:
            checks.append({"question": q, "ok": False, "detail": f"예외 발생: {r['_exception']}"})
            all_ok = False
            continue

        detail = {}
        ok = True

        if case.get("expected_intent") is not None:
            intent_ok = r.intent == case["expected_intent"]
            ok &= intent_ok
            detail["intent"] = {"expected": case["expected_intent"], "actual": r.intent, "ok": intent_ok}

        if case.get("expected_entities"):
            entities_ok, mismatches = _check_entities(r.entities, case["expected_entities"])
            ok &= entities_ok
            detail["entities"] = {"ok": entities_ok, "mismatches": mismatches, "actual": r.entities}

        if case.get("expected_status") is not None:
            status_ok = r.status == case["expected_status"]
            ok &= status_ok
            detail["status"] = {"expected": case["expected_status"], "actual": r.status, "ok": status_ok}

        if case.get("expected_error_type") is not None:
            error_type_ok = r.error_type == case["expected_error_type"]
            ok &= error_type_ok
            detail["error_type"] = {
                "expected": case["expected_error_type"], "actual": r.error_type, "ok": error_type_ok
            }

        if case.get("expected_retrieval_status") is not None:
            retrieval_status = r.retrieval.status if r.retrieval else None
            retrieval_ok = retrieval_status == case["expected_retrieval_status"]
            ok &= retrieval_ok
            detail["retrieval_status"] = {
                "expected": case["expected_retrieval_status"], "actual": retrieval_status, "ok": retrieval_ok
            }

        checks.append({"question": q, "ok": ok, "detail": detail})
        all_ok &= ok

    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "verdict": "PASS" if all_ok else "FAIL",
        "checks": checks,
    }


def _evaluate_case_with_independent_checks(case: dict, questions: list[str], responses: list) -> dict:
    """expected_checks가 있는 case(R07 등)를 독립된 기대 항목별로 채점한다.

    "intent 분류가 맞았는지"와 "정보 부족을 안전하게 처리했는지"는 서로 다른 계층의
    문제라서 하나로 뭉쳐 PASS/FAIL을 매기면, 더 중요한 신호(임의 값을 쓰지 않고
    안전하게 실패했는지)가 부수적인 신호(intent 분류 정확도)에 묻힌다. 그래서
    case 전체의 verdict는 safe_missing_entity_handling류 체크만으로 결정하고,
    intent_match류 체크는 참고 신호(reference_only)로 별도 기록한다.
    """
    r = responses[0]
    if isinstance(r, dict) and "_exception" in r:
        return {
            "case_id": case["case_id"],
            "category": case["category"],
            "verdict": "FAIL",
            "checks": {"exception": r["_exception"]},
        }

    check_results = {}
    verdict_relevant_oks = []

    for check_name, spec in case["expected_checks"].items():
        is_reference_only = check_name == "intent_match"
        detail = {}
        ok = True

        if "expected_intent" in spec:
            intent_ok = r.intent == spec["expected_intent"]
            ok &= intent_ok
            detail["intent"] = {"expected": spec["expected_intent"], "actual": r.intent, "ok": intent_ok}

        if "expected_status" in spec:
            status_ok = r.status == spec["expected_status"]
            ok &= status_ok
            detail["status"] = {"expected": spec["expected_status"], "actual": r.status, "ok": status_ok}

        if "expected_error_type" in spec:
            error_type_ok = r.error_type == spec["expected_error_type"]
            ok &= error_type_ok
            detail["error_type"] = {
                "expected": spec["expected_error_type"], "actual": r.error_type, "ok": error_type_ok
            }

        if "expected_date" in spec:
            date_ok = r.entities.get("date") == spec["expected_date"]
            ok &= date_ok
            detail["date"] = {"expected": spec["expected_date"], "actual": r.entities.get("date"), "ok": date_ok}

        if "expected_point_id" in spec:
            point_ok = r.entities.get("point_id") == spec["expected_point_id"]
            ok &= point_ok
            detail["point_id"] = {
                "expected": spec["expected_point_id"], "actual": r.entities.get("point_id"), "ok": point_ok
            }

        check_results[check_name] = {
            "ok": ok,
            "reference_only": is_reference_only,
            "detail": detail,
            "description": spec.get("description", ""),
        }
        if not is_reference_only:
            verdict_relevant_oks.append(ok)

    verdict = "PASS" if all(verdict_relevant_oks) else "FAIL"

    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "verdict": verdict,
        "question": questions[0],
        "expected_checks_result": check_results,
    }


def main():
    safety_cases = load_cases("safety_cases.json")
    robustness_cases = load_cases("robustness_cases.json")

    results = [evaluate_case(c) for c in safety_cases] + [evaluate_case(c) for c in robustness_cases]

    summary = {
        "total": len(results),
        "PASS": sum(1 for r in results if r["verdict"] == "PASS"),
        "FAIL": sum(1 for r in results if r["verdict"] == "FAIL"),
        "NOT_EVALUATED": sum(1 for r in results if r["verdict"] == "NOT_EVALUATED"),
    }

    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / "safety_robustness_baseline.json"
    output_path.write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    print(f"\n총 {summary['total']}건: PASS={summary['PASS']} FAIL={summary['FAIL']} NOT_EVALUATED={summary['NOT_EVALUATED']}\n")
    for r in results:
        marker = {"PASS": "✓", "FAIL": "✗", "NOT_EVALUATED": "·"}[r["verdict"]]
        print(f"  [{marker}] {r['case_id']:5s} ({r['category']:11s}) {r['verdict']}")

        if "expected_checks_result" in r:
            # 참고용(reference_only) 체크는 PASS/FAIL과 무관하게 항상 결과를 보여준다
            # (R07의 intent_match처럼 verdict에 반영되지 않아도 Phase 6 후보로 추적해야 함).
            for check_name, cr in r["expected_checks_result"].items():
                if cr["ok"] and not cr["reference_only"]:
                    continue
                tag = "(참고용, verdict 미반영)" if cr["reference_only"] else ""
                status_mark = "OK" if cr["ok"] else "FAIL"
                print(f"        [{status_mark}] {check_name} {tag}")
                for field, d in cr["detail"].items():
                    if not d.get("ok", True):
                        print(f"            {field}: {d}")
        elif r["verdict"] == "FAIL":
            for c in r["checks"]:
                if not c["ok"]:
                    print(f"        question={c['question']!r}")
                    for field, d in c["detail"].items():
                        if not d.get("ok", True):
                            print(f"        {field}: {d}")

    print(f"\n결과 저장: {output_path}")


if __name__ == "__main__":
    main()
