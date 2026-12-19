# Phase 9 — Experiment A(MIXED 질문 하위 요청 분해 기반 Single-shot Multi-Tool Selection) 실험 기록

## Hypothesis
Iterative Tool Calling(1순위 실험에서 기각)이 아니라, 기존 Single-shot 구조를
유지한 채 Tool Calling 프롬프트에 "복합 질문은 하위 요청으로 분해해 각 요청에
필요한 Tool을 모두 호출하라"는 지시만 최소 추가하면, Analysis+MES+RAG 같은
3-source 질문의 Tool Recall이 개선될 것이다.

## Before (Experiment B 채택 상태를 Baseline으로 고정)
| KPI | 값 |
|---|---|
| Baseline Required Tool Recall | 66.67% |
| Baseline Analysis+MES Recall | 75% |
| Baseline MES+RAG Recall | 0% |
| Baseline Analysis+MES+RAG Recall | 0% |
| Baseline Overall Quality Score | 83.15 |
| Multi-Source 12문항 pass rate | 25% |
| Tool Calling 15문항 pass rate | 86.67%(TC_MX_01 1건 노이즈성 FAIL 있었으나 재현 5/5 PASS로 확인됨) |
| pytest | 53/53 |

## Change
`agent/tool_calling.py`의 `_TOOL_CALLING_PROMPT`에 한 줄 지시만 추가(Router/
needs_rag/needs_mes/Tool Policy/RAG docstring은 전혀 수정하지 않음):

- v1: "질문이 여러 개의 독립된 요구를 담고 있을 수 있습니다... 그런 경우
  질문을 각각의 독립 요구로 나눠 생각하고... Tool 선택을 건너뛰면 안 됩니다."
- v2(완화 시도): "~하고 ~도", "~와 ~를 같이/둘 다" 같은 접속 표현이 있을
  때만 적용되도록 트리거 조건을 명시. "이런 접속 표현이 없는 단일 요청
  질문에서는 이 규칙을 적용할 필요가 없습니다"를 추가.

두 버전 모두 아래 Run에서 거의 동일한 패턴의 실패를 보여 v2를 최종본으로
Baseline/Holdout 3회씩 평가함.

## Run1 / Run2 / Run3 (Baseline 18문항, 3회 반복)

| KPI | Run1 | Run2 | Run3 | Mean |
|---|---|---|---|---|
| Required Tool Recall | 0.6111 | 0.5556 | 0.6667 | 0.6111 |
| Forbidden Tool Attempt | 0.0556 | 0.0556 | 0.0556 | 0.0556 |
| Wrong Argument Rate | 0.0556 | 0.1111 | 0.0 | 0.0556 |
| Analysis+MES Recall | 0.5 | 0.25 | 0.75 | 0.5 |
| **MES+RAG Recall** | **0.0** | **0.0** | **0.0** | **0.0** |
| **Analysis+MES+RAG Recall** | **0.0** | **0.0** | **0.0** | **0.0** |
| Overall Quality Score | 80.18 | 79.26 | 83.98 | 81.14 |

## Result (Baseline, Before 대비)
핵심 목표였던 **3-source(Analysis+MES+RAG)와 MES+RAG Tool Recall은 3회 모두
0%로 Before와 완전히 동일** - 개선 효과 없음. 오히려 전체 Required Tool
Recall(66.67%→61.11%)과 Overall Quality Score(83.15→81.14)가 소폭 악화됐고,
Wrong Argument Rate가 0%→5.56%로 새로 발생. Analysis+MES만 0.5 mean으로
Before(0.75)보다 낮아졌으나 분산이 매우 큼([0.5, 0.25, 0.75]).

## Holdout (10문항, 3회 반복)
| KPI | 값(3회 모두 동일) |
|---|---|
| Required Tool Recall | 60% |
| Analysis+MES Recall | **100%** |
| MES+RAG Recall | 0% |
| Analysis+MES+RAG Recall | 50% |
| Overall Quality Score | 81.00 |

Holdout에서는 Analysis+MES가 100%로 뚜렷이 좋았고 Analysis+MES+RAG도 50%로
Baseline(0%)보다 높게 나왔으나, Baseline에서 보인 추세(Analysis+MES 악화)와
방향이 엇갈려 **Baseline과 Holdout이 같은 방향으로 일관되게 개선됐다고 보기
어렵다**.

## Regression
- **pytest: 52 passed, 1 failed**(`test_mixed_question_returns_structured_and_rag_sources`
  는 v2에서는 통과했으나, 전체 조합에서 TC_MX_01이 Tool Calling eval 1회
  실행 중 FAIL로 나타남 - 별도 5회 재현에서는 5/5 PASS로 노이즈 범위 확인).
- **TC_FORBID_01이 5/5 안정적으로 Regression**: "7월 9일 Point 3의 SHAP
  기여도를 feature별로 자세히 수치로 보여줘"라는 질문(의도적으로 혼란을
  유도하는 adversarial case, 원래 `get_wafer_measurement`가 정답)에서,
  Before 코드는 5/5 정상이었는데 Experiment A 프롬프트 추가 후 5/5 전부
  `actual_tool_names=[]`(Tool 미호출)로 재현 가능하게 깨짐. v1→v2로 문구를
  완화해도 이 Regression은 전혀 개선되지 않음(오히려 v2에서도 동일하게
  5/5 재현).
  - Before(순수 코드)로 동일 질문 5회 재현: 5/5 모두 `get_wafer_measurement` 정상.
  - v1 적용 후: 5회 중 4회 Tool 미호출.
  - v2(완화) 적용 후: 5회 중 5회 모두 Tool 미호출(오히려 전부 실패로 악화).
- Multi-Source 12문항 pass rate는 25~33% 수준으로 유지(Before 25%와 유사,
  실행별 FAIL case 구성이 바뀌는 로컬 LLM 비결정성 범위).

## Trade-off
Analysis+MES(2-source) 조합에서는 프롬프트 추가가 하위 요청을 놓치지 않게
돕는 방향으로 작동하는 것으로 보이나(Holdout 100%), 정작 목표로 했던
3-source/MES+RAG 조합에는 전혀 영향을 주지 못했다. 동시에 프롬프트에 어떤
형태의 추가 지시를 넣든 완전히 무관해 보이는 단일 요청 질문(TC_FORBID_01)
에서 안정적인 Regression을 유발했다 - 로컬 7B 모델이 프롬프트 길이/복잡도
변화에 매우 민감하다는 신호로 해석된다.

## Conclusion: 기각

채택 기준 5개 중:
1. 3-source/Multi-Source Tool Recall 유의미한 개선 - **불충족**(3-source는
   Before와 완전히 동일하게 0%, MES+RAG도 0%).
2. Holdout에서도 같은 방향 개선 - **부분 불충족**(Baseline과 방향이 엇갈림).
3. Wrong Argument/Forbidden/Unnecessary 크게 악화 안 됨 - 부분 충족(Wrong
   Argument가 0%→5.56%로 소폭 발생, 치명적 수준은 아님).
4. 기존 Regression 없음 - **명백히 불충족**(TC_FORBID_01 5/5 재현 가능 Regression).
5. Tool Calls/query 과도한 증가 없음 - 충족.

목표했던 효과(3-source Tool Recall 개선)가 전혀 없으면서 새로운 재현 가능한
Regression(TC_FORBID_01)을 만들었으므로 **Adopt 기준을 충족하지 못해 기각**한다.
`agent/tool_calling.py`는 Experiment B 상태(git 커밋본)로 완전히 롤백했다
(`git diff` 없음으로 확인).

## Adopt / Reject: **Reject (Rollback 완료)**

## 남은 한계 / 다음 과제
- MES+RAG/Analysis+MES+RAG Tool Recall 0%는 Experiment A/B 어느 쪽으로도
  해결되지 않은 채 남아 있다. Tool Calling 프롬프트에 지시를 추가하는
  접근(Single-shot 유지) 자체의 한계일 가능성이 있다 - 로컬 7B 모델은
  프롬프트가 조금만 복잡해져도(단일 추가 규칙 한 줄만으로도) 엉뚱한 질문에서
  Tool 선택 자체를 포기하는 매우 취약한 패턴을 보인다.
- Ground Truth 기반 5단계 평가 체계를 정식화한 뒤, Retrieval 품질(Hit@K/MRR)
  개선은 별도 실험으로 다룬다(사용자 지시사항, 이번 Phase 범위 밖).
- 3-source Tool Recall 문제는 다음 후보(예: Tool 수 자체를 줄이는 Tool
  Policy 재설계, 또는 더 큰/다른 로컬 모델, 또는 애초에 기각했던 Iterative
  방식을 다른 트리거 조건으로 재검토)를 검토할 필요가 있으나, 이번 Phase
  에서는 추가로 시도하지 않는다(사용자 확인 필요).

## 관련 파일
- 최종 채택(=변경 없음) 코드: `agent/tool_calling.py` (Experiment B 상태 그대로)
- 시도했던 프롬프트 스냅샷: `phase9_expA_tool_calling_prompt_SNAPSHOT.py`
- 변경분 diff: `phase9_expA_decomposition_prompt.diff`
- Baseline/Holdout 3회 반복 원본: `phase9_expA_baseline_holdout_3runs/`
- Regression 실행 결과: `phase9_expA_multi_source_eval_AFTER.json`,
  `phase9_expA_tool_calling_eval_AFTER.json`
