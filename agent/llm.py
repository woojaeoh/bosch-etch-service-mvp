from __future__ import annotations

import os

from langchain_ollama import ChatOllama

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen2.5:7b"
DEFAULT_TIMEOUT_SEC = 60
DEFAULT_TEMPERATURE = 0.2

# 모델 객체를 가져오는 함수
def get_llm(
    model: str | None = None,
    base_url: str | None = None,
    temperature: float = DEFAULT_TEMPERATURE,
    timeout: int = DEFAULT_TIMEOUT_SEC,
) -> ChatOllama:
    """LangChain ChatOllama 인스턴스를 생성한다.

    model/base_url은 환경변수(OLLAMA_MODEL, OLLAMA_BASE_URL)로 오버라이드 가능.
    Ollama 서버가 꺼져 있어도 이 함수 자체는 실패하지 않는다(연결은 실제 invoke 시점에 시도됨).
    """
    resolved_model = model or os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)
    resolved_base_url = base_url or os.environ.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_BASE_URL)

    return ChatOllama(
        model=resolved_model,
        base_url=resolved_base_url,
        temperature=temperature,
        client_kwargs={"timeout": timeout},
    )


class OllamaConnectionError(RuntimeError):
    """Ollama 로컬 서버에 연결할 수 없을 때 발생시키는 명시적 오류."""

# 실제 질문을 보내는 함수
def invoke_llm(llm: ChatOllama, prompt: str) -> str:
    """프롬프트를 전달해 텍스트 응답을 받는다. Ollama 미기동 시 명확한 오류로 변환한다."""
    try:
        response = llm.invoke(prompt)
    except Exception as exc:  # noqa: BLE001 - 사용자에게 원인 그대로 전달
        raise OllamaConnectionError(
            f"[Ollama 연결 실패] 로컬 Ollama 서버({llm.base_url})에 연결할 수 없습니다. "
            f"`ollama serve`가 실행 중인지 확인하세요. (원인: {exc})"
        ) from exc

    content = response.content
    return content.strip() if isinstance(content, str) else str(content)
