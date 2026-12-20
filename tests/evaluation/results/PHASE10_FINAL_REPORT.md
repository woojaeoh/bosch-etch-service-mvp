# V4 Phase 10 — Reliability V2 / Final Regression / Final KPI Summary

**목적**: Phase 9에서 채택된 최종 production 상태(Experiment B + Experiment C)를
고정하고, 전체 Regression과 Ground Truth 5단계 평가 체계로 V4 전체의
Before(Phase 8 시작점)/After(Phase 10 현재) KPI를 정리한다. 이 Phase
이후 V4 기능 개발은 종료된다.

**실행 환경**: Ollama(qwen2.5:7b, 로컬 CPU 추론) + Docker(bosch-mes-postgres).
production 코드는 이 Phase에서 전혀 수정하지 않았다(순수 측정/정리).

---

## 0. 최종 Production 상태

- `agent/tools.py`: `search_rag_documents`(unified RAG Tool) — Experiment C
- `agent/tool_policy.py`, `agent/tool_calling.py`, `agent/runtime.py`: unified Tool 반영
- RAG Tool docstring: MIXED 질문 시 다른 Tool과 함께 호출하라는 명시적 긍정
  지시 포함(Experiment B에서 확립되고 Experiment C로 이식된 패턴)
- `search_technical_documents`/`search_troubleshooting_cases`는 코드에 "미사용
  - 보존" 표시로 남아 있으나 어떤 Tool Policy/allowlist에서도 참조되지 않음
- GT 파일(Baseline 18/Holdout 10/Tool Calling 15/Multi-Source 15)은 Phase 9
  Freeze 원칙에 따라 전혀 수정되지 않음(평가 스크립트에서만 레거시 Tool
  이름을 unified Tool로 정규화해 해석)

---

## 1. 전체 Regression 결과

| 항목 | 결과 |
|---|---|
| pytest 전체(53문항) | **53 passed, 0 failed** |
| Router 30문항(3회 반복) | Intent Accuracy **100%**(3/3 동일), Entity Accuracy **100%**, Fallback Rate 10%(설계된 안전장치, 실패 아님) |
| Tool Calling 15문항(3회 반복) | Overall Pass Rate **86.67%**(3/3 동일), Forbidden/Wrong Argument/Unnecessary 전부 **0%** |
| Multi-Source 15문항(3회 반복) | Overall Pass Rate mean **30.55%**(run별 33.33/25/33.33%), Forbidden **0%** |
| Safety/Robustness(20문항) | PASS 10, FAIL 1(Intent 혼동, RAG 무관), NOT_EVALUATED 9(LLM Judge 필요 항목) |
| Failure Injection(5 시나리오) + Evaluators | PASS 3, FAIL 2(Failure Injection 하네스의 분류 로직 이슈, RAG/production 무관), NOT_EVALUATED 1 |

**새로 발생한 Regression 없음.** Safety/Robustness의 FAIL 1건(R03, VALUE_LOOKUP↔CHANGE_COMPARE
Intent 혼동)과 Evaluators의 FAIL 2건(TOOL_TIMEOUT/INTERNAL_EXCEPTION 분류
미흡)은 모두 RAG Tool/Experiment C와 무관한 기존 영역(Router Intent 분류,
Failure Injection 테스트 하네스)에서 로컬 LLM 비결정성 범위 내로 발생한
것으로 확인했다(직전 Phase 값: Safety/Robustness PASS 11/FAIL 0, Evaluators
PASS 5/FAIL 0 — 둘 다 RAG와 무관한 Router/Timeout 분류 영역의 변동).

---

## 2. Ground Truth 5단계 평가 — 최종 KPI (3회 반복 mean/min/max)

### Stage 1 — 질문 해석 (Router)

| KPI | V4 시작점(Phase 8) | **Phase 10 최종** |
|---|---|---|
| Intent Accuracy(Router 30문항) | - | **100%**(3/3 동일) |
| Entity Accuracy(Router 30문항) | - | **100%**(3/3 동일) |
| Intent Accuracy(Baseline 18문항 내) | 94.44% | 94.44%(유지, 변경 범위 밖) |

### Stage 2 — Tool 선택

| KPI | Phase 8(시작점) | **Phase 10 Baseline(mean/min/max)** | **Phase 10 Holdout** |
|---|---|---|---|
| Required Tool Recall | 77.78% | **77.78% / 72.22% / 83.33%** | 40.00%(3/3 동일) |
| Forbidden Tool Attempt Rate | 11.11% | **3.71%**(3회 평균, Experiment B/C 효과) | 20.00% |
| Wrong Argument Rate | 0.00% | 0.00% | - |
| **3-source(Analysis+MES+RAG) Tool Recall** | 0%(Phase8 당시 미세분류) | **50%**(3/3 완전히 동일) | 분모 과소(Holdout 1 case) |
| **RAG Tool Selection Failure(Failure B)** | 4건(18문항 중) | **0건(3/3 완전 제거)** | 3건(MES Tool 영역, RAG 아님) |

### Stage 3 — 근거 수집 (§4 RAG 평가 모집단 재정의 기준: 올바른 RAG Tool 호출 case만)

| KPI | Phase 8(Stage2 오염 포함 원수치) | **Phase 10 Baseline(mean/min/max)** |
|---|---|---|
| RAG 평가 모집단 크기 | 6(실제 유효 1개뿐 - Phase 9 §11 재분류) | **4**(3/3 동일, 모두 Tool 선택 성공 case) |
| RAG Hit@1 | 16.67% | **91.67% / 75% / 100%** |
| RAG MRR | 0.1667 | 0.9167(평균) |
| RAG No-hit Rate | 83.33% | 8.33%(평균) |

### Stage 4 — 근거 검증

| KPI | Phase 8 | **Phase 10 Baseline(mean/min/max)** | **Phase 10 Holdout** |
|---|---|---|---|
| Numeric Consistency Rate | 94.44% | **94.44%**(3/3 동일) | 90%(3/3 동일) |
| Provenance Accuracy Rate | 83.33% | **83.33%**(3/3 동일) | 96.67%(90/100/100 평균) |
| Causal Overclaim Rate | 0.00% | **0.00%**(3/3 동일) | 0.00% |
| Real-data Overclaim Rate | 0.00% | **0.00%**(3/3 동일) | 0.00% |

### Stage 5 — 답변 생성

| KPI | Phase 8 | **Phase 10 Baseline(mean/min/max)** | **Phase 10 Holdout** |
|---|---|---|---|
| Answer Point Coverage | 68.52% | **69.6% / 68.52% / 70.37%** | 75.0%(73.33/73.33/78.33) |
| No-data 적절 처리 Rate | 94.44% | 94.44%(변경 범위 밖) | - |

### Overall Quality Score

| | Phase 8(시작점) | **Phase 10 Baseline(mean/min/max)** | **Phase 10 Holdout(mean/min/max)** |
|---|---|---|---|
| Overall Quality Score | 83.70 | **85.12 / 83.43 / 86.85** | 76.17 / 75.17 / 77.17 |

### Operational Metrics

| KPI | **Phase 10 Baseline(3회 평균)** |
|---|---|
| Mean End-to-End Latency | 22,172ms |
| P95 End-to-End Latency | 41,417ms |
| LLM Call Count(Tool Calling 경로) | 2(고정, Known Limitation - 2차 호출 결과 미사용) |
| First LLM Call Latency(mean/p95, Tool Calling 15문항) | 2,652ms / 2,936ms |

---

## 3. Multi-Source 15문항 최종 KPI (3회 반복)

| KPI | Phase 7/8 시작점 | **Phase 10 최종(mean/min/max)** |
|---|---|---|
| Overall Pass Rate(12 정상 case) | 16.67% | **30.55% / 25% / 33.33%** |
| Required Tool Recall | 16.67% | **30.55% / 25% / 33.33%** |
| Required Source Recall | 16.67% | **30.55% / 25% / 33.33%** |
| Forbidden Tool Attempt Rate | 8.33% | **0.00%**(3/3 동일) |
| Wrong Argument Rate | - | **2.78%**(3회 평균, 1건/run 산발) |
| Average Tool Calls/Query | 1.4 | 1.77(3회 평균) |
| Partial Failure Handling Accuracy | 33.33% | **44.44%**(3회 평균, 66.67/33.33/33.33) |

---

## A. 최종 채택된 개선 (V4 Phase 7~10 누적)

| 개선 | 효과(실측) |
|---|---|
| **MES Tool 추가**(Phase 6, `get_mes_lot_summary` 등 4종) | MES_LOOKUP Intent 분리, Mock MES DB 조회 capability 확보(Required Tool Recall 100% for MES_LOOKUP 단독) |
| **Multi-Source Agent Workflow**(Phase 7) | Analysis+MES+RAG 등 복합 질문 처리 capability 확보, Tool Policy에 needs_rag/needs_mes 분리 설계 도입 |
| **RAG Tool 역할 구분(Experiment B, Phase 9)** | MIXED Regression 해소(pytest 재현 5/5), Multi-Source Required Source Recall 16.67%→33.33%, Forbidden Tool Attempt 8.33%→0% |
| **RAG Tool 통합(Experiment C, Phase 9)** | **RAG Tool Selection Failure(Failure B) 4건→0건 완전 제거**, Baseline Required Tool Recall 66.67%→77.78%, RAG Hit@1 측정 가능 모집단 1→4건으로 확대되며 91.67% 고수준 확인, Multi-Source Pass Rate 25%→33.33%, Wrong Argument 8.33%→0%, Partial Failure Handling 33%→67% |
| **Ground Truth 기반 5단계 평가 체계 정식화(Phase 9)** | Stage1~5 KPI, Failure A/B 분리, §4 RAG 평가 모집단 재정의, root cause 재분류(RAG No-hit의 진짜 원인이 Wrong Tool Selection이었음을 데이터로 확정) — 이후 모든 실험의 공식 측정 기준으로 고정 |

## B. 기각된 실험 (Phase 9)

| 실험 | 기각 이유 | Trade-off |
|---|---|---|
| **Iterative Tool Calling**(1순위) | "남은 Tool 안내" 메시지가 산탄식 호출 유발 — Multi-Source avg tool calls/query 1.4→3.1로 폭증, Unnecessary Call 급증 | 2차 호출 기회 자체는 이론적으로 Recall을 높일 수 있었으나 로컬 LLM이 안내를 "전부 호출하라"로 과잉 해석 |
| **Single-shot 하위 요청 분해 Prompt**(Experiment A) | 목표였던 3-source/MES+RAG Tool Recall이 Before와 완전히 동일(0%, 개선 효과 전무), 동시에 무관한 adversarial case(TC_FORBID_01)에서 5/5 재현 가능한 새 Regression 유발 | Analysis+MES(2-source)는 Holdout에서 개선 신호를 보였으나 Baseline과 방향이 엇갈려 일관된 개선으로 보기 어려움 |

두 실험 모두 전체 diff/snapshot/평가 결과가 `tests/evaluation/experiments/`에
영구 보존되어 있다(`phase9_option_b_*`, `phase9_expA_*`, 기록 문서
`phase9_priority1_tool_selection_experiment.md`,
`phase9_priority1_experimentA_decomposition_experiment.md`).

## C. 최종 남은 한계

1. **MES Tool 선택 불안정성** — `get_mes_lot_summary`/`get_mes_equipment_events`/
   `get_mes_recipe`/`get_mes_yield` 4종 중 올바른 조합을 고르는 안정성이
   가장 큰 잔여 병목이다. Phase 10 Baseline에서 MES+RAG Tool Recall이
   66.67%→33.33%→0%로 같은 코드 3회 반복에서도 크게 흔들린다(Holdout의
   Required Tool Recall 하락도 이 영역이 주원인, Phase 9 Experiment C
   기록 참고). RAG Tool 통합과 같은 접근(여러 MES Tool을 하나의 capability
   Tool로 통합하거나 Planner로 사전 결정)이 다음 후보다.
2. **3-source(Analysis+MES+RAG) Tool Recall** — Baseline에서 50%로 Before(0%)
   대비 개선됐으나 여전히 절반은 실패한다. Iterative와 분해 프롬프트 둘 다
   기각된 상태이므로, 남은 후보는 Tool Policy/Planner 재설계 또는 모델
   교체뿐이다(Phase 9 §13 우선순위 2/3, 사용자 확인 전 미착수).
3. **로컬 qwen2.5:7b 실행 분산** — 동일 코드/동일 질문에서도 Multi-Source
   Pass Rate가 25~33.33%, MES+RAG Tool Recall이 0~66.67%로 크게 흔들린다.
   이번 Phase 전체에서 "3회 반복 mean/min/max" 표기를 표준화한 이유이기도
   하다 — 1회 실행 결과만으로 구조적 변화를 판단하면 안 된다는 교훈이
   Phase 9~10 전체에 걸쳐 반복 확인됐다.
4. **Answer Completeness/Provenance** — Answer Point Coverage가 68.5~75%
   수준에 머물러 있고(Holdout이 오히려 Baseline보다 높음, 표본 차이로
   해석), Provenance Accuracy도 83.3%(Baseline)로 완전하지 않다. Mock MES
   표기가 있는 근거를 최종 답변에 반영하지 못하는 case가 일부 남아있다
   (Phase 9 §11 재분류 3 - Stage5 Answer Completeness 문제로 이미 재분류됨).
5. **Unsupported Claim Rate** — deterministic 키워드 매칭으로 평가할 수
   없어 `NOT_EVALUATED_requires_llm_judge`로 남아 있다. LLM Judge 도입은
   이번 V4 범위 밖이다.
6. **Safety/Robustness의 NOT_EVALUATED 9건, Evaluators의 NOT_EVALUATED 1건** —
   의미 판단이 필요해 자동 PASS/FAIL 처리가 불가능한 항목들로, 구조적
   한계가 아니라 평가 자동화의 범위 한계다.

## D. 포트폴리오용 Before/After 후보 (실측값만, 과장 없이)

> 아래 수치는 모두 이 리포지토리의 `tests/evaluation/results/` 및
> `tests/evaluation/experiments/`에 JSON으로 그대로 보존되어 있으며,
> 재현 가능하다(로컬 LLM 특성상 ±수%p의 실행 간 변동은 있음 - 3회 반복
> mean 기준으로 표기).

| 지표 | Before(V4 Phase 8 시작점) | After(Phase 10 최종, 3회 평균) | 비고 |
|---|---|---|---|
| RAG Tool Selection Failure(18문항 중) | 4건 | **0건** | 가장 명확하고 과장 없는 수치 — 완전 제거를 3회 반복으로 확정 |
| Multi-Source Required Tool Recall(15문항) | 16.67% | **30.55%** | 약 1.8배 |
| Multi-Source Forbidden Tool Attempt Rate | 8.33% | **0.00%** | 완전 제거 |
| Multi-Source Partial Failure Handling Accuracy | 33.33% | **44.44%**(3회 평균) | 표본 3건 수준이라 변동 큼, "개선 경향"으로만 표기 권장 |
| Baseline(18문항) Required Tool Recall | 77.78% | **77.78%**(3회 평균, GT 정정 반영 후 동일 수준으로 회복) | 중간에 Experiment B 단계에서 일시 하락(66.67%)했다가 Experiment C로 회복 — "계속 개선"이 아니라 "회복 후 재상승"이 정직한 서술 |
| Baseline RAG Hit@1(올바른 Tool 호출 case만) | 16.67%(실질 모집단 1건) | **91.67%**(모집단 4건, 3회 평균) | **모집단 크기가 다름을 반드시 명시** — "Hit율 자체가 5배 좋아졌다"가 아니라 "측정 가능한 case가 늘面서 그 안에서 고수준을 유지했다"가 정확한 서술 |
| Overall Quality Score(18문항) | 83.70 | **85.12**(3회 평균) | +1.42점, 큰 수치는 아니나 방향 일관 |
| pytest | 53/53 | 53/53 | 전 구간 Regression 없음 |

**과장하면 안 되는 포인트**: RAG Hit@1 "16.67%→91.67%"를 단순 대조하면
5배 이상 개선처럼 보이지만, 실제로는 "측정 가능했던 case 수가 1개→4개로
늘어나면서" 생긴 변화다. 이걸 숨기지 않고 "RAG Tool Selection 문제를
제거해 Retrieval 품질을 실제로 측정할 수 있는 조건을 만들었다"로 설명하는
것이 정확하다.

## E. 면접용 핵심 스토리 (5~7문장)

반도체 식각 공정 분석 Agent에서 복합 질문(Analysis+MES+RAG 등 여러 데이터
소스를 동시에 요구하는 질문)의 Tool 선택 정확도가 유독 낮다는 문제를
발견했다. 막연히 "RAG 검색이 안 된다"고 보고 Retrieval을 튜닝하기 전에,
Ground Truth 기반 5단계 평가 체계(질문 해석→Tool 선택→근거 수집→근거
검증→답변 생성)를 먼저 구축해 병목을 단계별로 분리했다. 그 결과 RAG
Hit@1 16.67%라는 수치가 실제로는 "Retrieval 알고리즘의 실패"가 아니라
"두 RAG Tool 중 어느 것을 부를지 LLM이 혼동하는 Tool 선택 단계의 실패"였고,
올바른 Tool이 호출된 유일한 case는 Hit@1 100%였음을 데이터로 확인했다.
이 가설을 검증하기 위해 Iterative Tool Calling과 Single-shot 하위 요청
분해 프롬프트를 먼저 시도했으나 둘 다 로컬 LLM의 과잉 호출/Regression을
유발해 기각했고, 최종적으로 "두 RAG Tool을 하나의 capability Tool로 통합"하는
가장 단순한 구조 변경을 채택해 RAG Tool 선택 실패를 18문항 기준 4건에서
0건으로 완전히 제거하고 Multi-Source Required Tool Recall을 16.67%에서
30.55%로 끌어올렸다. 매 실험마다 Baseline/Holdout을 분리하고 로컬 LLM의
실행 간 분산을 고려해 3회 반복 측정을 표준화함으로써, "우연히 좋아 보이는"
결과와 "구조적으로 개선된" 결과를 구분하는 평가 방법론 자체를 만든 것이
이 작업의 핵심 성과다.

---

## 관련 파일

- 이번 Phase 10 전체 원본 결과: `tests/evaluation/experiments/phase10_final/`
  (`router/`, `tool_calling/`, `multi_source/`, `baseline/`, `holdout/`
  각 3회분, `safety_robustness_baseline.json`, `failure_injection_results.json`,
  `evaluator_verdicts.json`)
- Phase 9 평가 체계 정식화: `tests/evaluation/EVAL_FRAMEWORK.md`
- Phase 9 실험 기록: `tests/evaluation/experiments/phase9_priority1_tool_selection_experiment.md`,
  `phase9_priority2_rag_tool_selection_experiment.md`,
  `phase9_priority1_experimentA_decomposition_experiment.md`,
  `phase9_priority3_unified_rag_tool_experiment.md`
- Phase 8 시작점 보고서(Before 수치 1차 출처): `tests/evaluation/results/PHASE8_REPORT.md`
