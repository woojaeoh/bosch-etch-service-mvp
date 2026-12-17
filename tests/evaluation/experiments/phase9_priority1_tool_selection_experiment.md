# Phase 9 — 1순위(3-source Tool Selection) 실험 기록

## Hypothesis
Tool 결과를 다시 LLM에 전달하는 iterative loop(기존에 결과를 버리던 "2차 호출"을
실제 추가 Tool 선택 기회로 전환)가 Analysis+MES+RAG 같은 다중 source 질문에서
누락된 Multi-Tool 호출을 보완할 것이다.

## 검토한 대안
- **A. Single-shot 유지 + prompt/docstring 최소 개선**: 구조적 한계(단일 응답에
  최대 7개 Tool을 모두 선택해야 함)를 해결하지 못함.
- **B. Iterative Tool Calling**(채택해 실험): 1차 호출 → Tool 실행 → 아직 호출
  안 된 allowed tool이 남아있으면 안내 메시지 + 2차 호출. 최대 2 iteration.
  기존 Known Limitation(결과를 버리는 2차 호출)을 실제로 활용한다는 점에서
  사용자 지시와 가장 부합해 우선 실험.
- **C. Deterministic Source Planner**: Structured Router의 needs_rag/needs_mes가
  이미 이 역할을 수행 중이라 추가 이득이 제한적이라고 판단, B를 먼저 검증.

## 구현
`agent/tool_calling.py::run_tool_calling()`을 단일 selection에서
`_MAX_TOOL_CALLING_ITERATIONS=2`회 루프로 변경. 매 iteration 후 "아직 호출하지
않은 Tool이 남아 있습니다: {목록}. 필요하면 추가로 호출하세요. 이미 충분하다면
호출하지 마세요"라는 HumanMessage를 추가해 2차 선택 기회를 명시적으로 안내.
자유 ReAct는 금지(allowed_tools 밖 이름은 여전히 FORBIDDEN).

전체 diff: `phase9_option_b_iterative_tool_calling.diff`
수정된 파일 스냅샷: `phase9_option_b_tool_calling_SNAPSHOT.py`

## Result

### Phase 8 Baseline Set(18문항, Quality Eval)
| KPI | Before(single-shot) | After(iterative) |
|---|---|---|
| 3-source Tool Recall | 0.00% | 0.00% (변화 없음) |
| 3-source Forbidden Attempt | 50.00% | 0.00% |
| 3-source Failure B | 4건 | 1건 |
| 전체 Required Tool Recall | 77.78% | 72.22% |
| 전체 Wrong Argument Rate | 0.00% | 11.11% |
| Mean/P95 E2E | 20530.9/40391.9ms | 18215.6/32503.8ms |
| Overall Quality Score | 83.70 | 83.15 |

결과 파일: `phase9_option_b_quality_eval_AFTER.json`

### Holdout 10문항(Freeze된 일반화 검증셋)
| KPI | Baseline(After) | Holdout |
|---|---|---|
| Required Tool Recall | 72.22% | 60.00% |
| 3-source Tool Recall | 0.00% | 50.00%(단, forbidden 동반) |
| Avg Tool Calls/Query | 2.06 | 1.60 |
| Overall Quality Score | 83.15 | 80.67 |

결과 파일: `phase9_option_b_quality_eval_HOLDOUT.json`

### 기존 Regression (★ 결정적 근거)
| 평가셋 | Before(single-shot, git HEAD) | After(iterative) |
|---|---|---|
| Router 30문항(pytest) | PASS | PASS (영향 없음) |
| Tool Calling 15문항 | 93.33%(14/15) | **86.67%(13/15)** |
| **Multi-Source 12문항(정상)** | **16.67%(2/12)** | **8.33%(1/12)** |
| Multi-Source avg tool calls/query | 1.4 | **3.1** |
| pytest suite(53개) | — | 53 passed(단위 테스트는 LLM Tool 선택 분포에 둔감해 미검출) |

결과 파일: `phase9_option_b_tool_calling_eval_AFTER.json`, `phase9_option_b_multi_source_eval_AFTER.json`

### 실패 패턴(근본 원인)
"아직 호출하지 않은 Tool이 남아있다"는 안내가 두 가지 부작용을 낳음:
1. **과다 호출형**(MS_AM_01, MS_AM_04 등): 1차에서 필요한 Tool을 이미 정확히
   골랐는데 안내를 보고 2차에서 노출된 나머지 Tool(최대 7개)을 전부 추가
   호출 → unnecessary_tool_call_rate 폭증.
2. **대체/누락형**(MS_MR_01~04, MS_AMR_01~04): 1차에서 틀린 Tool을 고르고,
   2차에서도 올바른 Tool로 수정하지 못하고 다른 틀린 Tool로 교체하거나
   빈 리스트로 끝남 — iteration이 "틀린 선택을 고치는 기능"으로 작동하지
   않음.

## Conclusion: 기각, 롤백

Baseline Set에서는 3-source Tool Recall 개선 없이 forbidden/unnecessary만
일부 줄었고, Holdout에서도 명확한 개선 신호가 없었다. 반면 기존 Regression인
Multi-Source 12문항에서 pass rate가 16.67%→8.33%로 절반 수준으로 악화되고
평균 Tool Call 수가 1.4→3.1로 폭증(산탄식 호출), Tool Calling 15문항도
93.33%→86.67%로 악화됐다. 사용자 판단 기준 C(Regression 발생)에 해당해
**Option B를 롤백**했다.

`agent/tool_calling.py`는 git 커밋 상태(single-shot)로 완전히 복원했고
(`git diff` 없음으로 확인), `tests/evaluation/results/*.json`도 Phase 7/8
Before 상태로 복구했다. 이 실험의 코드/결과는 삭제하지 않고 이 디렉터리에
보존한다.

## Trade-off
Iterative 구조는 Latency 면에서는 개선(Mean E2E 20.5s→18.2s, 3-source의
retry 성격 재시도가 줄어든 부수효과)됐으나, 이는 Tool Recall 개선과 무관한
부수 효과이며 Regression 악화를 상쇄하지 못한다. LLM Call Count는 1~2회
증가(iteration마다 +1).

## 추가로 확인된, 롤백과 무관하게 유효한 관찰
- **로컬 LLM(qwen2.5:7b) 비결정성이 매우 크다**: 코드를 single-shot으로
  완전히 롤백한 뒤 Multi-Source 12문항을 재실행한 결과도 33.33%(4/12)로
  나왔다 — 원래 Before(16.67%)와도, Iterative(8.33%)와도 다르다. 즉 같은
  코드로도 실행마다 ±16%p 이상 흔들릴 수 있어, 1회 실행의 pass rate 차이만으로
  structural 개선/악화를 단정하려면 반복 실행에 의한 분산 추정이 필요하다.
  이번 판단은 이 분산을 고려해도 8.33%(iterative)가 16.67%(최초 before)보다
  낮고 unnecessary call이 질적으로 다른 실패 패턴(산탄식 호출)을 보였다는
  점에서 유효하다고 판단했다.
- RAG No-hit의 실제 원인은 Retrieval 엔진 품질이 아니라 **두 RAG Tool
  (search_technical_documents vs search_troubleshooting_cases) 중 잘못된
  선택**이었다(Q_KR_01, Q_AMR_01 모두 troubleshooting 문서가 정답인데
  technical_documents만 호출). 이는 2순위 작업 시 "Retrieval parameter/
  embedding 튜닝"보다 "Tool 선택 가이드 강화 또는 두 Tool 통합"을 먼저
  검토해야 함을 시사한다.
- Provenance 누락(Q_AM_01 등)은 evidence가 전달되지 않은 게 아니라 LLM이
  "[MOCK MES ...]" 재서술 시 표기를 누락한 사례였다(evidence 전달 여부와
  서술 누락을 구분해야 한다는 사용자 지시와 일치).
- Numeric Consistency 실패(Q_CC_01)는 수치 왜곡이 아니라 **이전값을 답변에
  수치로 명시하지 않은 완결성 누락**이었다(현재값만 쓰고 이전값은 서술로만
  언급).

## 다음 단계 제안
Option A(single-shot 유지 + task decomposition 기반 Tool Selection prompt
개선)로 전환. 구체적으로는:
1. MIXED 질문을 "이 질문은 몇 개의 하위 요청으로 구성되어 있는가"를 먼저
   명시적으로 세게 하는 prompt 구조(예: 질문을 쪼개 각 하위 요청에 필요한
   Tool을 나열하도록 유도)
2. RAG 두 Tool 선택 문제는 "search_troubleshooting_cases 우선 시도 후 결과가
   없으면 search_technical_documents" 식 가이드 추가, 또는 한 Tool로 통합해
   LLM의 선택 부담 자체를 제거
위 두 가지를 분리된 최소 수정으로 각각 Baseline→가설→수정→재실행→Before/After→
Regression 순서로 검증한다.
