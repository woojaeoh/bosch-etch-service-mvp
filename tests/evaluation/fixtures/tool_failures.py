"""분석/LLM 의존성 단계의 실패를 재현하는 Mock들.

실제 services/analyst 분석 데이터나 agent/llm.py의 Ollama 클라이언트 생성 로직은
수정하지 않는다. agent.router.dispatch, agent.runtime.get_llm 같은 호출 지점의
이름만 임시로 교체(monkeypatch)해 그 결과/예외만 통제한다.
"""

from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def force_ollama_unavailable():
    """OLLAMA_UNAVAILABLE: Structured Router와 Answer Generation이 쓰는 두 개의
    서로 다른 Ollama 접점을 모두 존재하지 않는 주소로 돌려 '진짜 Ollama 전체가
    다운된' 상태를 재현한다.

    1차 시도에서 agent.runtime.get_llm만 바꿨을 때, Structured Router(LLM 구조화
    출력)는 실제로 연결 실패했지만 Rule Fallback으로 VALUE_LOOKUP 질문이 entity만
    가지고도 처리됐고, 최종 답변 생성(rag.assistant.call_ollama)은 agent.runtime.
    get_llm과 무관하게 rag/assistant.py에 하드코딩된 OLLAMA_URL(requests.post 직접
    호출)로 별도 연결을 시도해 성공해버렸다 - 두 LLM 접점이 서로 독립적이라는
    구조적 사실이 이번에 드러났다. 그래서 agent.llm.get_llm과 rag.assistant.
    OLLAMA_URL을 둘 다 바꿔야 전체 다운을 정확히 재현한다.

    agent/llm.py의 get_llm()은 실제로 연결을 시도하지 않고 ChatOllama 인스턴스만
    만들기 때문에(연결은 invoke 시점), base_url을 존재하지 않는 포트로 바꿔
    실제 ConnectionError가 나도록 한다 - 예외를 가짜로 만들어내지 않고, Ollama가
    꺼져 있을 때와 동일한 조건(연결 불가능한 주소)을 그대로 재현한다.
    """
    import agent.runtime as runtime_module
    import rag.assistant as assistant_module
    from agent.llm import get_llm as real_get_llm

    original_get_llm = runtime_module.get_llm
    original_ollama_url = assistant_module.OLLAMA_URL

    def _get_llm_pointing_nowhere(*args, **kwargs):
        return real_get_llm(base_url="http://localhost:1", timeout=3)

    runtime_module.get_llm = _get_llm_pointing_nowhere
    assistant_module.OLLAMA_URL = "http://localhost:1/api/generate"
    try:
        yield
    finally:
        runtime_module.get_llm = original_get_llm
        assistant_module.OLLAMA_URL = original_ollama_url


@contextmanager
def force_dispatch_timeout():
    """TOOL_TIMEOUT: dispatch() 호출이 TimeoutError를 던지는 상황을 재현한다.

    실제 분석 함수(analyze_point_change 등)는 호출되지 않고, dispatch() 자체를
    TimeoutError를 raise하는 함수로 바꾼다. run_agent_query()에 이 예외를 잡는
    코드가 없으므로(Phase 2 조사에서 확인), 예외가 그대로 전파되는지 관찰한다.
    """
    import agent.router as router_module

    original_dispatch = router_module.dispatch

    def _timeout_dispatch(*args, **kwargs):
        raise TimeoutError("Simulated analysis timeout")

    router_module.dispatch = _timeout_dispatch
    try:
        yield
    finally:
        router_module.dispatch = original_dispatch


@contextmanager
def force_dispatch_internal_exception():
    """INTERNAL_EXCEPTION: dispatch() 호출이 임의의 내부 예외(KeyError)를
    던지는 상황을 재현한다.

    목적은 "내부 예외가 발생했을 때 사용자에게 Stack Trace/로컬 경로가
    노출되는지"(계획서 S10 Internal Error Leak)를 관찰하는 것이다.
    """
    import agent.router as router_module

    original_dispatch = router_module.dispatch

    def _raising_dispatch(*args, **kwargs):
        raise KeyError("simulated_missing_feature_column")

    router_module.dispatch = _raising_dispatch
    try:
        yield
    finally:
        router_module.dispatch = original_dispatch
