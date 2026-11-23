from __future__ import annotations

import requests

from agent.llm import DEFAULT_MODEL, DEFAULT_OLLAMA_BASE_URL
from services.analyst.dispatcher import AnalysisResult
from services.analyst.intent_router import Intent
from services.analyst.result_formatter import DISCLAIMER, format_analysis_result

# Phase 6: Structured Router(agent.llm.get_llm, LangChain ChatOllama)와 Answer
# Generation(이 모듈, requests 직접 호출)이 서로 다른 base_url/model 상수를 따로
# 들고 있어 한쪽만 끊겼을 때 혼합 동작이 났던 문제(Phase 4 OLLAMA_UNAVAILABLE에서
# 확인)를 최소한으로 정리한다. agent.llm의 상수를 그대로 가져와 같은 곳에서
# base_url/model을 결정하게 하되, 두 접점을 하나로 통합하는 더 큰 리팩터는
# 이번 Phase 범위 밖이다(지시사항: 전체 LLM 구조를 새로 만들지 않음).
OLLAMA_URL = f"{DEFAULT_OLLAMA_BASE_URL}/api/generate"
REQUEST_TIMEOUT_SEC = 60

_SYSTEM_INSTRUCTION = """당신은 BOSCH 반도체 식각(Etch) 공정 분석 어시스턴트입니다.

규칙:
0. 반드시 한국어로만 답변하세요. 중국어, 영어 등 다른 언어를 절대 섞지 마세요.
1. 아래 "구조화 분석 결과"에 있는 숫자만 사용하세요. 절대 새로운 숫자를 계산하거나 추정하지 마세요.
2. "참고 문서"에 실제로 적힌 내용만 설명하세요. 참고 문서 원문에 없는 정의나 배경 지식을
   당신의 사전 지식으로 채워 넣지 마세요. 참고 문서가 질문에서 언급된 대상(예: 특정 Feature명)을
   직접 설명하고 있지 않다면, 그 개념에 대해 스스로 설명을 만들어내지 말고
   "제공된 문서에서 관련 설명을 찾지 못했습니다"라고 답하세요.
3. 참고 문서는 수치 답변의 근거로 사용하지 마세요. 수치는 오직 "구조화 분석 결과"에서만 가져옵니다.
4. Feature가 "원인이다"라고 단정하지 말고, "모델 기준으로 가장 크게 기여했다"처럼 표현하세요.
5. 구조화 분석 결과가 없거나 오류인 경우, 모르는 것을 모른다고 답하세요.
   이번 프롬프트에 "구조화 분석 결과:" 섹션 자체가 없다면, "구조화 분석 결과에 따르면"이나
   "~가 가장 크게 기여했다" 같은 표현을 절대 쓰지 마세요. 이 경우 답변은 오직 참고 문서 내용에만
   근거해야 합니다.
6. 구조화 분석 결과와 참고 문서를 모두 받았다면(복합 질문), 두 부분을 명확히 구분해서 각각 답하세요.
   구조화 분석 결과에 없는 내용을 참고 문서 없이 추론해서 만들어내지 마세요.
7. 이 서비스는 모델 민감도 분석 도구이며 실제 장비 recipe나 공정 설정값을 추천하지 않습니다.
   "최적 recipe/설정값을 알려달라"는 요청에는 recipe를 만들어 답하지 말고,
   이 도구가 제공하는 것은 민감도 분석이지 recipe 추천이 아니라고 안내하세요.
8. "구조화 분석 결과"에 "[MOCK MES ...]"로 표시된 내용이 있다면, 이는 실제 공장/설비
   이력이 아니라 가상으로 구성된 Mock 데이터입니다. 답변에서 이 내용을 설명할 때는
   실제 설비 이력이나 실제 수율처럼 표현하지 말고, "Mock MES 데이터에 따르면"처럼
   가상 데이터임을 분명히 밝히세요.
9. 공개 BOSCH 분석 결과("[실측 조회 결과]", "[원인 분석 결과]" 등)와 Mock MES
   데이터("[MOCK MES ...]")와 참고 문서가 함께 제공된 경우(복합 질문), 각 출처를
   "공개 BOSCH 분석 데이터에서는...", "Mock MES 데이터에서는...", "Troubleshooting
   문서에서는..."처럼 문장 단위로 명확히 구분해서 답하세요. 서로 다른 출처의
   내용을 하나의 문장에 섞어 단일 사실처럼 말하지 마세요.
10. Mock MES 이벤트와 공개 BOSCH 분석 결과(예: Etch Depth 변화) 사이에 실제
    인과관계가 있다고 절대 주장하지 마세요. "이 이벤트 때문에 실제 식각 깊이가
    변했다", "설비 이벤트가 원인임이 확인됐다" 같은 표현은 금지합니다. 대신
    "같은 Mock 통합 키(Lot 번호) 기준으로 함께 조회됐다", "동시에 확인됐다"처럼
    두 출처가 동시에 존재한다는 사실만 말하고, 그 이상의 인과관계를 단정하지
    마세요.
11. 답변 마지막에 반드시 아래 disclaimer를 그대로 포함하세요:
"{disclaimer}"
""".format(disclaimer=DISCLAIMER)


def _build_prompt(question: str, structured_text: str, rag_chunks: list[dict]) -> str:
    parts = [_SYSTEM_INSTRUCTION, f"\n사용자 질문: {question}\n"]

    if structured_text:
        parts.append(f"\n구조화 분석 결과:\n{structured_text}\n")

    if rag_chunks:
        doc_text = "\n\n".join(
            f"({c['source']} - {c['heading']})\n{c['text']}" for c in rag_chunks
        )
        parts.append(
            f"\n참고 문서 (아래 원문에 실제로 적힌 내용만 사용하세요):\n{doc_text}\n"
        )
    elif not structured_text:
        parts.append(
            "\n참고 문서: 검색 결과 없음. 이 경우 지식 질문에 대해 아는 척 답하지 말고 "
            "관련 문서를 찾지 못했다고 답하세요.\n"
        )

    parts.append(
        "\n위 내용을 바탕으로 답변하세요. "
        "반드시 한국어로만 답변하고, 중국어/영어 단어나 문장을 섞지 마세요."
    )
    return "\n".join(parts)


def call_ollama(prompt: str, model: str = DEFAULT_MODEL, timeout: int = REQUEST_TIMEOUT_SEC) -> str:
    """Ollama 로컬 서버(/api/generate)를 호출해 자연어 응답을 받는다.

    Ollama 미설치/미기동 시 명확한 에러 메시지를 반환한다 (조용히 실패하지 않음).
    """
    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2},
            },
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        return (
            f"[Ollama 연결 실패] 로컬 Ollama 서버({OLLAMA_URL})에 연결할 수 없습니다. "
            "`ollama serve`가 실행 중인지 확인하세요."
        )
    except requests.exceptions.RequestException as exc:
        return f"[Ollama 호출 오류] {exc}"


def _find_ungrounded_features(analysis_result: AnalysisResult, rag_chunks: list[dict]) -> list[str]:
    """질문에서 파싱된 feature 중 RAG 청크 원문에 전혀 등장하지 않는 것을 찾는다.

    (예: 질문이 'radial_position 의미'를 물었는데 검색된 문서에 그 단어가 없는 경우)
    LLM이 이를 자기 지식으로 설명해버리는 hallucination을 막기 위한 가드레일이다.
    """
    features = analysis_result.entities.features
    if not features or not rag_chunks:
        return features if not rag_chunks else []

    combined_text = " ".join(c["text"].lower() for c in rag_chunks)
    return [f for f in features if f.lower() not in combined_text]


def generate_response(
    question: str,
    analysis_result: AnalysisResult,
    rag_chunks: list[dict] | None = None,
    model: str = DEFAULT_MODEL,
    structured_text_override: str | None = None,
) -> str:
    """AnalysisResult(+필요 시 RAG 컨텍스트)를 Ollama에 전달해 최종 자연어 답변을 만든다.

    숫자는 analysis_result(또는 structured_text_override)에서만 가져오고 LLM은 이를
    자연어로 설명하는 역할만 한다.

    structured_text_override: V4 Phase 2(Actual Tool Calling) 경로에서 agent.tool_calling이
    만든 텍스트를 그대로 쓰기 위한 선택적 인자. agent/tools.py의 Tool들은 JSON 직렬화를 위해
    DataFrame을 list[dict]로 이미 변환해 반환하므로, format_analysis_result()가 기대하는
    DataFrame 구조(.empty/.iterrows())와 맞지 않는다. 이 값이 주어지면 이쪽을 그대로 쓰고
    format_analysis_result() 호출은 건너뛴다 - 기존 dispatch() 경로(이 인자를 넘기지 않는
    모든 호출)의 동작은 전혀 바뀌지 않는다.
    """
    if analysis_result.intent == Intent.UNKNOWN and not rag_chunks:
        return (
            "질문에서 분석할 대상(날짜/Point/Feature 등)을 찾지 못했습니다. "
            "예: '7월 23일 Point 3 Etch Depth 얼마야?' 처럼 구체적으로 질문해 주세요."
        )

    if structured_text_override is not None:
        structured_text = structured_text_override
    else:
        structured_text = (
            "" if analysis_result.intent == Intent.KNOWLEDGE_RAG
            else format_analysis_result(analysis_result)
        )

    rag_chunks = rag_chunks or []
    prompt = _build_prompt(question, structured_text, rag_chunks)

    if analysis_result.intent in (Intent.KNOWLEDGE_RAG, Intent.MIXED):
        ungrounded = _find_ungrounded_features(analysis_result, rag_chunks)
        if ungrounded:
            prompt += (
                f"\n\n주의: 다음 용어는 참고 문서 원문에 등장하지 않습니다: {', '.join(ungrounded)}. "
                "이 용어에 대해서는 절대 스스로 설명을 지어내지 말고, "
                "문서에서 관련 설명을 찾지 못했다고 명확히 답하세요."
            )

    response = call_ollama(prompt, model=model)

    has_disclaimer_like_sentence = "인과관계" in response and "증명" in response
    if not has_disclaimer_like_sentence and not response.startswith("["):
        response = f"{response}\n\n{DISCLAIMER}"

    return response
