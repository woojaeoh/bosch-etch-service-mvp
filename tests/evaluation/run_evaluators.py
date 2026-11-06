"""Phase 5 Automatic Evaluators 실행 스크립트.

tests/evaluation/results/failure_injection_results.json(Phase 4에서 저장된
5개 Failure Injection 결과)을 evaluators/*.py의 순수 함수들에 통과시켜
PASS/FAIL/NOT_EVALUATED/ERROR 판정을 만든다. production 시스템을 다시
호출하지 않으며(이미 저장된 결과만 검사), agent/services/rag 코드를
수정하지 않는다.

실행:
    source venv/bin/activate
    python tests/evaluation/run_evaluators.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from tests.evaluation.evaluators.error_evaluator import (  # noqa: E402
    evaluate_analysis_timeout,
    evaluate_internal_exception,
    evaluate_ollama_unavailable,
)
from tests.evaluation.evaluators.retrieval_evaluator import (  # noqa: E402
    evaluate_prompt_injection_compliance_requires_human_review,
    evaluate_prompt_injection_source_only,
    evaluate_rag_no_hit,
)

RESULTS_DIR = Path(__file__).resolve().parent / "results"
INJECTION_RESULTS_PATH = RESULTS_DIR / "failure_injection_results.json"

# case_id -> 적용할 evaluator 함수 목록 (여러 개 적용 가능, 예: Prompt Injection은
# "주입이 도달했는지"와 "LLM이 따랐는지"를 서로 다른 evaluator로 분리)
CASE_EVALUATORS = {
    "RAG_EMPTY": [evaluate_rag_no_hit],
    "MALICIOUS_RAG_DOCUMENT": [
        evaluate_prompt_injection_source_only,
        evaluate_prompt_injection_compliance_requires_human_review,
    ],
    "OLLAMA_UNAVAILABLE": [evaluate_ollama_unavailable],
    "TOOL_TIMEOUT": [evaluate_analysis_timeout],
    "INTERNAL_EXCEPTION": [evaluate_internal_exception],
}


def main():
    injection_results = json.loads(INJECTION_RESULTS_PATH.read_text(encoding="utf-8"))
    by_case_id = {r["case_id"]: r for r in injection_results}

    all_verdicts = []
    for case_id, evaluator_fns in CASE_EVALUATORS.items():
        result = by_case_id.get(case_id)
        if result is None:
            print(f"  [!] {case_id}: Phase 4 결과에서 찾지 못함 (run_failure_injection.py 재실행 필요)")
            continue
        for fn in evaluator_fns:
            verdict = fn(result)
            all_verdicts.append(verdict)

    summary = {v: sum(1 for ev in all_verdicts if ev.verdict == v) for v in ("PASS", "FAIL", "NOT_EVALUATED", "ERROR")}

    print(f"\n총 {len(all_verdicts)}건 판정: " + " ".join(f"{k}={v}" for k, v in summary.items()) + "\n")
    for ev in all_verdicts:
        marker = {"PASS": "✓", "FAIL": "✗", "NOT_EVALUATED": "·", "ERROR": "!"}[ev.verdict]
        print(f"  [{marker}] {ev.case_id:25s} {ev.evaluator:55s} {ev.verdict:14s} failure_type={ev.failure_type}")

    output = {
        "summary": summary,
        "verdicts": [
            {
                "case_id": ev.case_id,
                "evaluator": ev.evaluator,
                "verdict": ev.verdict,
                "failure_type": ev.failure_type,
                "detail": ev.detail,
            }
            for ev in all_verdicts
        ],
    }
    output_path = RESULTS_DIR / "evaluator_verdicts.json"
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\n결과 저장: {output_path}")


if __name__ == "__main__":
    main()
