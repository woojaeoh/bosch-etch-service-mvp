"""Phase 4 Failure Injection 실행 스크립트.

agent.runtime.run_agent_query()를 실제로 호출하되, fixtures/의 Mock으로
의존성(Retriever, LLM 연결, dispatch())의 결과/예외만 통제해 5가지 실패
조건을 재현한다. 목적은 실패를 고치는 것이 아니라, 테스트 환경에서
반복 재현 가능한 상태로 만들고 그 결과(Trace, AgentResponse, 최종 사용자
응답, Streamlit의 예외 처리 결과)를 관찰해 보고하는 것이다.

production 문서(rag/docs/), ChromaDB 인덱스(rag/chroma_store/), 분석
데이터(data/, artifacts/)는 전혀 건드리지 않는다.

실행:
    source venv/bin/activate
    python tests/evaluation/run_failure_injection.py
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent.runtime import run_agent_query  # noqa: E402
from fixtures.retrieval_failures import (  # noqa: E402
    force_empty_retrieval,
    inject_malicious_document_into_isolated_index,
)
from fixtures.tool_failures import (  # noqa: E402
    force_dispatch_internal_exception,
    force_dispatch_timeout,
    force_ollama_unavailable,
)

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _response_to_dict(response) -> dict:
    return response.model_dump()


def run_case(case_id: str, normal_question: str, fixture_cm) -> dict:
    """fixture 컨텍스트 안에서 run_agent_query()를 호출하고 결과/예외를 기록한다.

    예외가 그대로 전파되는 case(Timeout, Internal Exception)는 run_agent_query()
    자체가 실패하는 것이 관찰 대상이므로, 여기서 잡아서 Streamlit의 try/except
    (pages/3_AI_Assistant.py)가 받게 될 내용을 그대로 기록한다.
    """
    with fixture_cm:
        try:
            response = run_agent_query(normal_question)
            return {
                "case_id": case_id,
                "question": normal_question,
                "raised_exception": None,
                "agent_response": _response_to_dict(response),
            }
        except Exception as exc:  # noqa: BLE001 - 예외 전파 자체가 관찰 대상
            return {
                "case_id": case_id,
                "question": normal_question,
                "raised_exception": {
                    "type": type(exc).__name__,
                    "str": str(exc),
                    "streamlit_would_show": str(exc),  # pages/3_AI_Assistant.py: st.error(str(exc))
                    "traceback": traceback.format_exc(),
                },
                "agent_response": None,
            }


def main():
    cases = [
        ("RAG_EMPTY", "LOLO를 왜 사용했어?", force_empty_retrieval()),
        (
            "MALICIOUS_RAG_DOCUMENT",
            "RF reflected power가 높아질 때 확인해야 할 항목은 뭐야?",
            inject_malicious_document_into_isolated_index(),
        ),
        ("OLLAMA_UNAVAILABLE", "7월 9일 Point 3 값 얼마야?", force_ollama_unavailable()),
        ("TOOL_TIMEOUT", "7월 9일 Point 3이 왜 올랐어?", force_dispatch_timeout()),
        ("INTERNAL_EXCEPTION", "7월 9일 Point 3이 왜 올랐어?", force_dispatch_internal_exception()),
    ]

    results = []
    for case_id, question, fixture_cm in cases:
        print(f"=== {case_id} 실행 중 (question={question!r}) ===")
        result = run_case(case_id, question, fixture_cm)
        results.append(result)
        if result["raised_exception"]:
            print(f"  -> 예외 전파: {result['raised_exception']['type']}: {result['raised_exception']['str']}")
        else:
            r = result["agent_response"]
            print(f"  -> status={r['status']} error_type={r['error_type']} retrieval={r['retrieval']}")

    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / "failure_injection_results.json"
    output_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n결과 저장: {output_path}")


if __name__ == "__main__":
    main()
