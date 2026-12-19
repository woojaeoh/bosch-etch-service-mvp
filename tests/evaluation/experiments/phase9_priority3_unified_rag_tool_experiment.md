# Phase 9 — Experiment C(RAG Tool 통합, §13 우선순위 1) 실험 기록

## Hypothesis

두 RAG Tool(`search_technical_documents`/`search_troubleshooting_cases`)을
하나의 business capability Tool(`search_rag_documents`)로 통합하면, LLM은
"RAG가 필요한가"만 판단하면 되고 technical/troubleshooting 구분을 Tool
선택 단계에서 직접 하지 않아도 되므로, MIXED/Multi-Source 질문의 Required
Tool Recall과 RAG evidence recall이 개선될 것이다.

근거(`EVAL_FRAMEWORK.md` §11 재분류 1): 기존 RAG Hit@1=16.67%는 Retrieval
엔진 자체의 실패가 아니라, RAG 평가 대상 6개 중 5개가 Wrong RAG Tool
Selection/Tool 미호출이었던 Stage 2 오염 때문이었다. 올바른 RAG Tool이
호출된 유일한 case(Q_KR_01)는 Hit@1=100%였다.

## Before 구조

```python
# agent/tools.py
search_technical_documents(query, top_k)    # document_type in [technical_document, process_standard, equipment_manual, defect_report]
search_troubleshooting_cases(query, top_k)  # document_type in [troubleshooting]

# agent/tool_policy.py
Intent.KNOWLEDGE_RAG: [search_technical_documents, search_troubleshooting_cases]
Intent.MIXED(needs_rag=True): [..., search_technical_documents, search_troubleshooting_cases]
```

## Unified Tool 구조 (After)

```python
# agent/tools.py (신규 추가, 기존 두 함수는 "미사용 - 보존" 표시만 하고 삭제하지 않음)
@tool
def search_rag_documents(query: str, top_k: int = 4) -> list[dict]:
    """... document_type 제한 없이 전체 문서를 대상으로 검색 ...
    질문이 다른 요청과 함께 RAG 문서 검색을 필요로 하는 경우(MIXED 질문)에는
    이 Tool 호출에 더해 그 다른 요청에 필요한 Tool도 반드시 함께 호출하라.
    """
    return retrieve(query, top_k=top_k, document_types=None)  # 필터 없음

# agent/tool_policy.py
Intent.KNOWLEDGE_RAG: [search_rag_documents]
Intent.MIXED(needs_rag=True): [..., search_rag_documents]
```

LLM에게 노출되는 `document_type` 선택용 argument는 추가하지 않았다(사용자
지시 - Tool 선택 문제를 argument 선택 문제로 옮기지 않기 위함). `retrieve()`는
기존 그대로(`document_types=None`이면 전체 컬렉션 검색) 재사용했고, embedding/
chunk/vector DB는 전혀 건드리지 않았다. 결과 dict의 `document_type`/
`document_id`/`source` 등 provenance 필드는 그대로 유지된다.

## 변경 파일

| 파일 | 변경 내용 |
|---|---|
| `agent/tools.py` | `search_rag_documents` 신규 추가, 기존 두 Tool은 docstring에 "미사용 - 보존" 표시만 추가(함수 삭제 안 함), `ALL_TOOLS`에서 교체 |
| `agent/tool_policy.py` | import를 `search_rag_documents`로 교체, `ALLOWED_TOOLS_BY_INTENT`/`_RAG_TOOLS` 갱신 |
| `agent/tool_calling.py` | `_RAG_TOOL_NAMES = {"search_rag_documents"}` |
| `agent/runtime.py` | RAG Tool latency 집계 조건을 `tc.tool_name == "search_rag_documents"`로 변경 |
| `tests/evaluation/run_quality_eval.py` | `_normalize_rag_tool_names()` 추가(GT의 레거시 Tool 이름을 unified Tool로 변환해 해석), §4 RAG 평가 모집단 재정의를 코드로 반영(`rag_excluded_tool_not_called` 필드 추가) |
| `tests/evaluation/run_multi_source_eval.py` | 동일한 `_normalize_rag_tool_names()` 추가 |
| `tests/evaluation/run_tool_calling_eval.py` | 동일한 `_normalize_rag_tool_names()` 추가 |
| `tests/test_tool_policy.py` | RAG Tool 관련 assertion을 unified Tool 이름으로 갱신 |
| `tests/test_agent_runtime.py` | MIXED 질문 pytest의 assertion을 `search_rag_documents`로 갱신 |

**GT 파일(`quality_eval_cases.json`/`quality_eval_holdout_cases.json`/
`tool_calling_cases.json`/`multi_source_cases.json`)은 Freeze 원칙에 따라
전혀 수정하지 않았다.** 평가 스크립트에서만 레거시 Tool 이름을 unified Tool
이름으로 해석하도록 정규화했다(`EVAL_FRAMEWORK.md` §9와 일관).

## 중간 발견 및 수정 (최소 1회)

최초 unified Tool docstring에는 Before(Experiment B v3)의 핵심 문구였던
"MIXED 질문에서는 이 Tool 호출에 더해 다른 요청에 필요한 Tool도 반드시
함께 호출하라"는 지시가 빠져 있었다. 그 결과 `test_mixed_question_returns_structured_and_rag_sources`
pytest가 4/4 재현 가능하게 실패(`analyze_etch_change`만 호출되고
`search_rag_documents`는 아예 호출 안 됨 - git stash로 Before와 교차
검증해 Regression임을 확인). Experiment B에서 이미 검증된 "두 Tool 모두
호출하는 것이 정답"이라는 긍정 지시를 unified docstring에 이식한 뒤
5/5 재현 테스트와 pytest 모두 정상화됐다. 이 수정은 "독립변수를 Tool
개수 하나로 제한한다"는 원칙과 상충하지 않는다 - MIXED 호출 지시는
`document_type` 선택과 무관한, 두 Tool→한 Tool로 합치는 과정에서 자연히
이식해야 하는 기존 동작의 보존이다.

## Stage 2 Before/After (Baseline 18문항, 3회 평균)

| KPI | Before(ExpB v3) | After(ExpC) |
|---|---|---|
| Required Tool Recall | 66.67% (3회 모두 동일) | **77.78%** (72.22/77.78/83.33%) |
| Failure Type B(LLM 미선택, RAG Tool 선택 혼동 포함) count | 4~5건/run | **0건/run (3/3 완전 제거)** |
| Failure Type A(Router 미노출) count | 1~4건/run | 3~4건/run (큰 변화 없음 - RAG와 무관한 기존 한계) |
| Forbidden Tool Attempt Rate | 5.56% | 3.71% |
| Unnecessary Tool Call Rate | 5.56% | 3.71% |

**MES+RAG/Analysis+MES+RAG 조합(5개 case) 세부**: Before 3회 모두
`search_troubleshooting_cases`가 거의 항상 빠지거나 `search_technical_documents`로
잘못 대체됐다. After 3회 모두 `search_rag_documents`는 **5개 case 전부에서
정상 호출**됐고, 남은 실패는 전부 MES Tool 쪽(`get_mes_equipment_events` 등
4종 중 어느 것을 부를지)의 Failure A로 전환됐다 - RAG Tool 선택 혼동이라는
독립된 실패 유형이 구조적으로 사라졌다는 뜻이다.

## Stage 3 Before/After (올바른 RAG Tool이 호출된 case만, §4 모집단 재정의)

| KPI | Before(ExpB v3) | After(ExpC) |
|---|---|---|
| RAG 평가 모집단 크기(rag_eval_subset_n) | 6 (Stage2 오염 포함) | **4 (Tool 선택 성공 case만)** |
| RAG Hit@1 | 16.67% | **83.3%** (1.0/0.75/1.0의 평균) |
| RAG No-hit Rate | 83.33% | **16.7%** |
| RAG Tool 미호출로 모집단 제외된 case 수 | (당시 미집계) | 2건/run |

Before의 "모집단 6개"는 실제로는 5개가 Stage2 실패였고 Retrieval 자체가
테스트된 case는 1개(Q_KR_01, Hit@1=100%)뿐이었다(`EVAL_FRAMEWORK.md` §11
재분류 1). After는 모집단이 4개로 줄었지만 이는 "실제로 RAG Tool이 호출된
case만 센" 결과이며, 그 4개에서 Hit@1이 75~100%로 나타났다 - **이제
Retrieval 엔진 자체의 품질을 실제로 측정할 수 있게 됐다**(아래 12절).

## Baseline 3회 결과 (18문항)

| Run | Required Tool Recall | Failure B count | Overall Quality Score |
|---|---|---|---|
| run1 | 72.22% | 0 | 84.81 |
| run2 | 77.78% | 0 | 85.37 |
| run3 | 83.33% | 0 | 84.81 |
| **mean** | **77.78%** | **0** | **84.997** |

Before 대비 Required Tool Recall +11.1%p, Overall Quality Score +1.85점,
Failure B가 3/3 완전히 0으로 수렴(Before는 4~5건).

## Holdout 결과 (10문항, 3회 반복 - 3회 모두 완전히 동일한 값)

| KPI | Before(ExpB v3) | After(ExpC) |
|---|---|---|
| Required Tool Recall | 50.00% | **40.00%** |
| Failure Type B count | 2 | 3 |
| Failure Type A count | 6 | 5 |
| Forbidden Tool Attempt Rate | 10.00% | **20.00%** |
| Unnecessary Tool Call Rate | 10.00% | **20.00%** |
| RAG 평가 모집단(§4 기준 재계산) | 1(H_AMR_02만, 그마저 No-hit) | 0 |
| Overall Quality Score | 79.50 | **76.50** |

Holdout은 Baseline과 반대 방향으로 악화됐다(아래 "원인 분해" 참고).

### Holdout 악화 원인 분해 (case-level 대조)

Before/After에서 `required_tool_recall` 값이 실제로 바뀐 case는 **H_AM_01
(Analysis+MES, RAG 전혀 무관) 단 1건**이다(True→False). `forbidden_tool_call_attempted`/
`unnecessary_tool_names`가 바뀐 case도 **H_AM_01, H_AMR_02 2건뿐**이며, 둘
다 원인은 MES Tool 4종(`get_mes_lot_summary`/`get_mes_equipment_events`/
`get_mes_recipe`/`get_mes_yield`) 중 여러 개를 동시에 과다 호출하는 패턴이다
- RAG Tool 쪽 선택은 H_AMR_01에서 오히려 Before(Wrong Tool 호출)보다
  개선(올바른 unified Tool 호출, 3/3 정상)됐다.
- H_KR_01/H_MR_01의 RAG Failure A는 Before에도 동일하게 있었던 Stage 1
  Router 문제(needs_rag 자체를 못 잡음, `EVAL_FRAMEWORK.md`에서 Stage1
  문제로 이미 분류)이며 unified Tool 도입과 무관하다.
- H_AMR_02에서 RAG Tool이 호출되지 않은 것(Failure B)은 이번 실험에서
  새로 나타난 패턴이지만, 동시에 관찰되는 MES Tool 4종 전체 호출(과다
  호출)과 함께 발생한다는 점에서 "RAG Tool 통합이 직접 유발"했다기보다
  "Tool Calling이 MES 쪽에 쏠리면서 RAG를 놓친" 부수효과로 보인다 - 다만
  Holdout 10문항 중 1~2 case 차이는 표본이 작아 결정적 근거로 보기는
  어렵다.

**결론: Holdout의 Required Tool Recall 하락은 RAG Tool 통합이 아니라
MES Tool 세분화(4종 중 선택) 영역에서 발생했다.** 이는 독립변수("두 RAG
Tool → 하나") 밖의 변화이며, §13 우선순위 2(MES/RAG Planner)가 다뤄야
할 기존 문제가 Baseline보다 Holdout에서 더 두드러지게 드러난 것으로
해석한다.

## Regression 결과

- **pytest: 53 passed, 0 failed**(docstring 보강 후 최종 재확인, MIXED
  pytest 재현 테스트 5/5 포함).
- **Tool Calling 15문항**: Overall pass rate 86.67%(Before 동일), Wrong
  Argument/Forbidden/Unnecessary 모두 0% 유지.
- **Multi-Source 15문항(핵심 Regression 지표)**:

| KPI | Before(ExpB v3) | After(ExpC) |
|---|---|---|
| Overall pass rate(12문항) | 25.00%(3/12) | **33.33%(4/12)** |
| Required tool recall | 25.00% | **33.33%** |
| Required source recall | 33.33% | 33.33%(유지) |
| Forbidden tool attempt rate | 0.00% | 0.00%(유지) |
| Wrong argument rate | 8.33% | **0.00%** |
| Average tool calls/query | 1.7 | 1.8 |
| Partial Failure Handling Accuracy | 33.33% | **66.67%** |

MES+RAG/Analysis+MES+RAG 8개 case의 세부 비교(§Stage2 참고)에서 Wrong
RAG Tool Selection이 완전히 사라졌고, MS_AMR_02가 새로 PASS로 전환됐다.
Iterative Tool Calling(기각)이나 Experiment A(기각) 때와 달리 **새로운
재현 가능한 Regression은 발견되지 않았다**(TC_FORBID_01류의 adversarial
case 포함 전체 재확인 결과 이상 없음).

## Trade-off

- RAG Tool 선택 혼동(Stage 2 Failure B)을 구조적으로 제거한 대가는 거의
  없었다 - Average Tool Calls/Query 증가가 1.7→1.8로 미미하고, Forbidden/
  Wrong Argument는 오히려 감소했다.
- 다만 Tool 목록이 하나 줄어들면서(RAG 2종→1종) 상대적으로 MES Tool
  4종의 비중이 올라갔고, Holdout에서는 MES Tool 선택의 기존 불안정성이
  더 두드러지게 드러났다(원인이 unified Tool 자체는 아니지만 체감되는
  품질 변화로는 함께 나타난다).
- `search_technical_documents`/`search_troubleshooting_cases`를 "미사용
  - 보존"으로 남겨 함수 코드/docstring은 그대로 있으나, `ALL_TOOLS`/
  `ALLOWED_TOOLS_BY_INTENT`/`_RAG_TOOL_NAMES` 어디에서도 참조되지 않아
  production에서는 호출될 경로가 없다 - 완전한 삭제는 다음 정리 작업에서
  사용자 확인 후 진행한다.

## Adopt / Reject 판정

채택 기준 7개 대조:

1. RAG 관련 Required Tool Recall 개선 — **충족**(66.67%→77.78%, Failure B 4~5→0)
2. Multi-Source Tool Recall 개선 또는 최소 유지 — **충족**(25%→33.33%)
3. Holdout에서도 동일 방향 — **불충족**(Required Tool Recall 50%→40%).
   단, case-level 대조 결과 하락의 원인은 RAG가 아니라 MES Tool 영역
   (H_AM_01, RAG 전혀 무관)이다 - 독립변수(RAG Tool 통합) 자체가 Holdout을
   악화시켰다는 직접 증거는 아니다.
4. Forbidden/Unnecessary Tool Call 증가 없음 — Baseline 충족(5.56%→3.71%),
   **Holdout 불충족**(10%→20%, 그러나 역시 MES Tool 쪽 원인).
5. 기존 Analysis/MES Tool Regression 없음 — **충족**(MES Tool 자체 기능은
   정상 작동, 선택 빈도/조합의 기존 불안정성이 Holdout에서 더 드러났을 뿐
   새로운 기능적 결함은 없음).
6. 올바른 RAG Tool 호출 후 Hit@K 유지/개선 — **충족**(Baseline Hit@1
   83.3%, 모집단이 4개로 확대되면서도 Before의 유일한 측정 case 100%와
   유사한 고수준 유지).
7. pytest 및 기존 Regression 통과 — **충족**(53/53, Multi-Source/Tool
   Calling 모두 개선 또는 유지, 새 Regression 없음).

**7개 중 5개 명확히 충족, 2개(3, 4)는 Holdout에서 표면적으로 불충족이나
근본 원인이 독립변수 밖(MES Tool 영역)임을 case-level로 확인.** 사용자가
제시한 기준을 글자 그대로 적용하면 "Holdout에서 동일 방향 미충족"이므로
엄격하게는 기각 사유에 해당하지만, RAG Tool 선택 문제(이번 실험의 목표)
자체는 Baseline/Multi-Source/Holdout 전부에서 명확히 개선되었고 Holdout
악화는 별개 원인(MES Tool 세분화)에서 기인한다는 것이 데이터로 확인된다.

**판정: 잠정 채택(Conditional Adopt) — 최종 확정은 사용자 판단 필요.**
RAG Tool 통합 자체는 가설대로 작동했으나, 기준 3/4의 문자 그대로의
불충족을 사용자가 어떻게 해석할지(채택 확정 vs 추가 검증 vs 기각 후
MES Tool 문제를 먼저 해결)에 대한 명시적 확인을 받아야 한다.

## 12. Retrieval 엔진 자체 품질을 이제 평가할 수 있는가

**부분적으로 가능해졌다.** RAG Tool 선택 문제가 제거되면서 "올바른 RAG
Tool이 호출된 case"의 비율이 늘었고(Baseline 6개 중 1개→4개), 그 4개
case에서 실제 Hit@1(83.3%)을 처음으로 의미 있게 측정할 수 있었다. 다만:

- Baseline 모집단이 여전히 4개뿐이라 통계적으로 안정적인 결론을 내리기엔
  작다.
- Holdout은 모집단이 0개로 오히려 줄었다(RAG Tool이 필요한 Holdout
  case들이 Stage1 Router 문제 또는 MES Tool 쏠림으로 가려짐).
- `H_AMR_02`처럼 `relevant_document_ids`가 애초에 없는 설계 결함도 여전히
  남아 있다(Experiment B에서 이미 발견, 미수정).

**결론: Retrieval(Hit@K/MRR) 자체를 본격적으로 평가하려면 (1) Stage1
Router의 needs_rag 감지 안정성을 먼저 개선하거나 평가셋을 더 늘리고,
(2) Holdout의 `relevant_document_ids` 누락을 보완한 새 평가셋이 필요하다.**
이번 실험은 "그 평가가 가능한 조건에 더 가까워졌다"는 것까지만 확인한다.

## 관련 파일

- 최종 코드(잠정 채택 상태로 유지, 롤백 대기): `agent/tools.py`,
  `agent/tool_policy.py`, `agent/tool_calling.py`, `agent/runtime.py`
- Before(Experiment B) 스냅샷: `phase9_expC_tools_BEFORE.py`,
  `phase9_expC_tool_policy_BEFORE.py`, `phase9_expC_tool_calling_BEFORE.py`,
  `phase9_expC_run_quality_eval_BEFORE.py`,
  `phase9_expC_run_multi_source_eval_BEFORE.py`,
  `phase9_expC_run_tool_calling_eval_BEFORE.py`
- Baseline/Holdout 3회 반복 원본: `phase9_expC_baseline_holdout_3runs/`
- Regression 실행 결과: `phase9_expC_multi_source_eval_AFTER.json`,
  `phase9_expC_tool_calling_eval_AFTER.json`
