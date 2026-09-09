"""agent/llm.py의 get_llm()이 실제 로컬 Ollama 서버와 정상 통신하는지 확인하는 수동 점검 스크립트.

실행:
    source venv/bin/activate
    python scripts/test_llm_connection.py

사전 조건: `ollama serve` 실행 중 + qwen2.5:7b pull 완료.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.llm import OllamaConnectionError, get_llm, invoke_llm  # noqa: E402


def main() -> int:
    print("[1/2] get_llm() 단독 실행 확인...")
    llm = get_llm()
    print(f"  ok: model={llm.model}, base_url={llm.base_url}")

    print("[2/2] 실제 Ollama 질의 확인...")
    try:
        answer = invoke_llm(llm, "1+1은 몇이야? 숫자만 답해줘.")
    except OllamaConnectionError as exc:
        print(f"  FAIL: {exc}")
        return 1

    print(f"  ok: response={answer!r}")

    if not answer:
        print("FAIL: 응답이 비어 있습니다.")
        return 1

    print("\nDay 1 LLM 연동 점검 통과.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
