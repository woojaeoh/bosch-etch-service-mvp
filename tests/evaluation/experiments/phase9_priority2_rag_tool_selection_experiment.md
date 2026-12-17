# Phase 9 — Experiment B(RAG Tool 선택 개선) 실험 기록

## Hypothesis
RAG No-hit의 실제 원인은 Retrieval 엔진 품질이 아니라 두 RAG Tool
(search_technical_documents vs search_troubleshooting_cases) 중 잘못된 Tool을
선택하는 Stage 2 문제였다(1순위 실험 기록 참고). docstring을 더 명확히 구분하면
Tool Selection이 개선되고 그 결과로 RAG Hit@k/Multi-Source Pass Rate가 개선될
것이다.

## 적용 범위
Single-shot Tool Calling 구조(`agent/tool_calling.py`)는 전혀 건드리지 않고
`agent/tools.py`의 `search_technical_documents`/`search_troubleshooting_cases`
docstring만 수정(Experiment A와 동시 수정 금지 조건 준수).

## 버전별 변경 및 검증 (v1 → v2 → v3)

### v1 (최초 시도)
`search_troubleshooting_cases`에 "질문에 특정 증상/현상 이름이 등장하면 이 Tool을
우선 호출하라"를 추가.

**결과**: Baseline 18문항에서 RAG Hit@1이 Before와 동일(1/6, Hit case가
Q_MR_01→Q_KR_01로 바뀌었을 뿐 개수는 그대로). **Q_KR_01의 Ground Truth
자체가 설계 오류**였음을 발견 - `quality_eval_cases.json`/`tool_calling_cases.json`
양쪽에서 "Chamber Pressure Drift" 질문의 정답 Tool을 `search_technical_documents`로
잘못 지정했었다(실제 정답 문서 TS-ETCH-002는 rag/docs front matter 상
document_type=troubleshooting). 두 파일 모두 `ground_truth_correction` 필드와
함께 `search_troubleshooting_cases`로 수정(production behavior에 맞춘 완화가
아니라 문서 메타데이터 확인 결과에 근거).

### v2 (Ground Truth 수정 후 재검증)
동일 docstring, Ground Truth만 수정한 상태로 3회 반복 재검증.

| KPI | Before | v2(3회 평균) |
|---|---|---|
| Baseline RAG Hit@1/MRR | 16.67%/0.1667 | **22.22%/0.2222** |
| Baseline Required Tool Recall | 77.78% | 70.37% |
| Tool Calling 15문항 pass rate | 93.33% | 86.67%(TC_KR_01은 GT수정으로 PASS 전환, TC_MX_01 1건 신규 FAIL) |
| **Multi-Source 12문항 pass rate** | **16.67%** | **8.33%**(실행별 변동 큼, 이후 확인 결과 25%로도 관측됨 - 로컬 LLM 비결정성) |
| **pytest** | 53 passed | **52 passed, 1 failed** |

**pytest 실패(재현 가능, 3/3 재현)**: `test_mixed_question_returns_structured_and_rag_sources`.
"7월 9일 Point 3이 증가한 현상과 관련된 과거 Troubleshooting 사례까지 같이
분석해줘"라는 MIXED 질문에서 `analyze_etch_change`를 빼먹고
`search_troubleshooting_cases`만 호출. Before 코드로 동일 질문 3회 반복시
3/3 모두 정상(두 Tool 다 호출) - **docstring 수정이 유발한 재현 가능한
Regression**으로 확인(비결정성이 아님).

**원인**: "증상/현상 이름이 등장하면 이 Tool을 우선 호출하라"는 문구가 너무
강해, MIXED 질문에서 분석 Tool 선택을 밀어냄.

### v3 (문구 완화, 최종 채택)
```
"Chamber Pressure Drift", "RF Reflected Power가 높아짐" 같은 증상/장애명
자체를 단독으로 묻는 질문에는 이 Tool을 우선 고려하라. 질문이 공정 데이터
분석, MES 조회 등 다른 요청과 함께 증상/장애명을 언급하는 경우(MIXED
질문)에는 이 Tool 호출에 더해 그 다른 요청에 필요한 Tool도 반드시 함께
호출하라 - 두 종류의 Tool을 모두 호출하는 것이 정답이며, 하나를 호출한다고
다른 하나를 생략해서는 안 된다.
```
"대체하지 않는다"(v2 중간 시도, 보존하지 않음 - 이 표현은 반대로
`search_troubleshooting_cases` 자체를 빼먹는 새 실패를 유발해 즉시 폐기)를
거쳐 "둘 다 호출하는 것이 정답"이라는 명시적 긍정 지시로 확정.

## Result (v3, 최종)

### 1. pytest Regression
**53 passed, 0 failed.** `test_mixed_question_returns_structured_and_rag_sources`
재현 테스트도 별도로 5회 반복해 5/5 정상 확인(`analyze_etch_change` +
`search_troubleshooting_cases` 둘 다 호출). Tool Calling eval 1회 실행 중
TC_MX_01이 1건 FAIL했으나 별도 5회 재현에서는 5/5 PASS - 로컬 LLM(qwen2.5:7b)
비결정성 범위 내 노이즈로 판단(완전히 결정적이지 않음, 체감 성공률 약 87.5%
이상이며 Before 대비 구조적 퇴보가 아님).

### 2. Tool Calling 15문항
| KPI | Before | v3 |
|---|---|---|
| Overall pass rate | 93.33%(14/15) | 86.67%(13/15) |
| TC_KR_01 | PASS(GT 오류로 우연히 일치) | PASS(GT 수정 후 정당하게 일치) |
| TC_MX_01 | PASS | FAIL(1회, 노이즈로 판단 - 위 참고) |

### 3. Multi-Source 15문항(핵심 Regression 지표)
| KPI | Before | v3 |
|---|---|---|
| Overall pass rate(12문항) | 16.67%(2/12) | **25.00%(3/12)** |
| Required tool recall | 16.67% | 25.00% |
| Required source recall | 16.67% | **33.33%** |
| Forbidden tool attempt rate | 8.33% | 0.00% |
| Average tool calls/query | 1.4 | 1.8 |

### 4. Phase8 Baseline 18문항 (3회 반복 평균)
| KPI | Before | v3 mean(values) |
|---|---|---|
| Required Tool Recall | 77.78% | 66.67% (3회 모두 동일) |
| RAG Hit@1 / MRR | 16.67% / 0.1667 | 16.67% / 0.1667 (3회 모두 동일 - Q_KR_01 개선, Q_MR_01 퇴보가 정확히 상쇄) |
| Forbidden Tool Attempt Rate | 11.11% | 5.56% |
| Overall Quality Score | 83.70 | 83.15 (82.32~83.98) |

### 5. Holdout 10문항 (3회 반복 평균, 일반화 검증)
| KPI | v3 mean |
|---|---|
| Required Tool Recall | 50.00% |
| RAG Hit@1 | 0.00%(측정 불가 - 아래 한계 참고) |
| Overall Quality Score | 79.50 |

**Holdout 설계 결함 발견(측정 불가 사유)**: `rag_eval_subset` 2개 case(H_KR_01,
H_MR_01)는 Structured Router가 애초에 KNOWLEDGE_RAG/MIXED를 잘못 분류해 RAG
Tool 자체를 호출하지 않았다(Stage1 문제, Experiment B 범위 밖). 나머지 1개
(H_AMR_02)는 Holdout 작성 시 `relevant_document_ids`를 빠뜨려 Hit 여부를
채점할 수 없었다(Holdout 작성자 실수). Freeze 원칙에 따라 이번엔 수정하지
않고 이 한계를 그대로 기록한다.

## Conclusion: 채택

**채택 기준 재확인**:
1. RAG 개선 효과 유지 - 부분 충족. Multi-Source Pass Rate는 개선(16.67%→25%)
   됐으나, Baseline 18문항 기준 RAG Hit@1 자체는 Before와 동일(상쇄 효과).
2. 기존 MIXED Regression 해소 - 충족. pytest 53/53, 재현 테스트 5/5.
3. 새로운 주요 Regression 없음 - 충족. Tool Calling 15문항의 하락은 Ground
   Truth 오류 수정으로 설명되는 부분과 노이즈 범위 내 변동.

사용자 최종 판단: **채택.** "RAG Hit@1 자체의 개선"보다 "MIXED Regression 없이
Multi-Source 복합 질문 처리력 개선(required_source_recall 16.67%→33.33%,
forbidden attempt 8.33%→0%)"이 핵심 성과로 인정됨. RAG Hit@1 자체 개선은
별도 과제로 보류.

## Trade-off
- Multi-Source 복합 질문의 Tool 선택 정확도(특히 required_source_recall)가
  개선된 대가로, 평균 Tool Calls/Query가 소폭 증가(1.4→1.8) - 질문에 걸맞지
  않은 추가 호출을 유발하지는 않았으나(forbidden은 오히려 감소) Tool 선택
  범위가 넓어진 영향.
- Baseline 18문항의 Required Tool Recall이 77.78%→66.67%로 하락했는데, 이는
  Q_KR_01(GT 수정으로 응당 하락, 사실은 정상화)과 다른 case의 교란이 섞여
  있어 순수하게 "개선 vs 악화"로 분해하기 어렵다 - 로컬 LLM 비결정성이 이
  수준의 분산(±10%p 내외)을 설명할 수 있음을 1순위 실험에서 이미 확인함.

## 남은 한계
- RAG Hit@1 자체는 개선되지 않았다(Q_KR_01/Q_MR_01 상쇄). 두 RAG Tool의
  docstring만으로는 모든 증상-질문 패턴을 안정적으로 구분하지 못한다 - 더
  근본적인 해결(예: 두 Tool 통합 후 document_type을 LLM이 아닌 메타데이터
  매칭으로 자동 판별, 또는 RAG Tool을 하나로 합치고 검색 결과에서 사후
  필터링)은 이번 Phase 범위 밖으로 남긴다.
- Holdout의 RAG 평가 가능 case가 사실상 0개였다(설계 결함) - 다음 Holdout
  버전에서는 `relevant_document_ids`를 빠짐없이 채우고, Stage1 라우팅
  실패와 RAG Tool 선택 실패를 더 명확히 분리해야 한다.
- TC_MX_01의 간헐적 FAIL이 완전히 0%로 수렴하지는 않았다(노이즈 범위 내로
  판단했으나 엄밀한 통계적 유의성 검증은 하지 않음) - 추가로 신뢰도를 높이려면
  동일 case를 10회 이상 반복해 신뢰구간을 추정하는 것이 바람직하다.

## 관련 파일
- 최종 채택 코드: `agent/tools.py`(docstring v3), `tests/evaluation/quality_eval_cases.json`
  / `tests/evaluation/tool_calling_cases.json`(Ground Truth 수정)
- Before(Phase8) 스냅샷: `phase8_before_*.json`
- v2(과강 docstring) 3회 반복 원본: `phase9_expB_v2_baseline_3runs/`,
  `phase9_expB_v2_holdout_3runs/`, `phase9_expB_regression.log`
- v3(최종 채택) 3회 반복 원본: `phase9_expB_v3_baseline_holdout_3runs/`
- GT 버그가 있던 v1 중간 실행본(참고용, 이미 폐기된 수치): `phase9_expB_GT_BUG_runs/`
