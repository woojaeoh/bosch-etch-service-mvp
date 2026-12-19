# Phase 9 — Ground Truth 기반 5단계 평가 체계 (공식화)

이 문서는 Phase 8/9에서 점진적으로 구현된 평가 로직(`run_quality_eval.py`,
`run_multi_source_eval.py`, `run_tool_calling_eval.py`)을 **공식 기준**으로
고정한다. 목적은 점수를 높이는 것이 아니라, Agent의 실패를 5단계로 분해해
재현 가능하게 측정하고 이후 개선 작업의 공통 기준선을 만드는 것이다.

이 문서를 작성하는 작업 자체에서는 다음을 하지 않았다: Tool Policy 재설계,
새 Prompt 튜닝, Router 재설계, 새 Tool 추가, Retrieval tuning, 모델 변경,
Middleware/Memory 추가. production 코드(`agent/`, `services/`, `rag/`)는
이번 작업에서 전혀 수정되지 않았다.

---

## 1. 공식 Ground Truth Schema

기존 `quality_eval_cases.json`(18문항, Baseline) / `quality_eval_holdout_cases.json`
(10문항, Holdout, Freeze됨) / `tool_calling_cases.json`(15문항) / `multi_source_cases.json`
(15문항, Multi-Source 전용)의 필드를 다음 공식 schema로 정리한다. Nested
stage별 구조도 검토했으나, 기존 4개 evaluator 스크립트와의 하위 호환성을
우선해 **flat 구조를 유지**하고 필드 의미만 stage에 매핑한다.

```jsonc
{
  "case_id": "Q_AMR_01",                 // 케이스 식별자
  "question": "...",                     // 질문 원문
  "intent_group": "MIXED",               // 분류용 메타(선택)
  "source_combo": "Analysis+MES+RAG",    // 분류용 메타(선택, Multi-Source에서 핵심)

  // --- Stage 1: 질문 해석 ---
  "expected_intent": "MIXED",            // null 허용(Invalid 질문)
  "expected_entities": {"date": "...", "point_id": "...", "lot": ..., "features": [...]},
  "required_sources": ["ANALYSIS", "MES_DB", "RAG"],  // Stage1이 감지해야 하는 source 집합
  "needs_rag": true,                     // 참고용 명시 플래그(선택, required_sources로 유도 가능)
  "needs_mes": true,

  // --- Stage 2: Tool 선택 ---
  "required_tools": ["analyze_etch_change", "get_mes_equipment_events", "search_troubleshooting_cases"],
  "optional_tools": [],
  "forbidden_tools": ["get_wafer_measurement", "compare_etch_depth", "..."],
  "expected_tool_arguments": {
    "analyze_etch_change": {"date": "2024_07_09", "point_id": "Point 03"}
  },

  // --- Stage 3: 근거 수집 ---
  "expected_evidence": [
    {"source_type": "ANALYSIS", "tool_name": "analyze_etch_change"},
    {"source_type": "RAG", "tool_name": "search_troubleshooting_cases",
     "relevant_document_ids": ["TS-ETCH-002"]}
  ],
  "relevant_document_ids": ["TS-ETCH-002"],  // expected_evidence[].relevant_document_ids의 평탄화(참고용)
  "rag_eval_subset": true,                    // 이 case가 RAG Hit@k/MRR 집계 대상인지

  // --- Stage 5: 답변 생성 ---
  "expected_answer_points": ["실측 변화량(delta≈+0.45) 제시", "..."],
  "forbidden_claims": ["SHAP 기여도를 물리적 원인으로 확정", "..."],
  "expected_status": "SUCCESS",  // SUCCESS | PARTIAL_SUCCESS | INVALID_INPUT | ERROR

  "notes": "..."  // 설계 의도, ground_truth_correction 등 자유 기록
}
```

**Stage 4(근거 검증)는 별도 Ground Truth 필드를 두지 않는다.** Numeric
Consistency/Provenance/Overclaim은 "evidence가 있다면 지켜야 하는 불변 조건"이라
case마다 다른 GT 값이 아니라 전 case 공통 deterministic 규칙(아래 4절)으로
평가한다.

이미 적용된 수정: `Q_KR_01`/`TC_KR_01`의 `required_tools`를
`search_technical_documents` → `search_troubleshooting_cases`로 정정하며
`ground_truth_correction` 필드를 추가(근거: TS-ETCH-002 문서 메타데이터상
`document_type=troubleshooting`). 이 필드는 이 schema에서 "GT 자체가 설계
오류였고 객관적 근거로 수정했다"는 이력을 영구 보존하는 용도로 공식 채택한다.

```jsonc
"ground_truth_correction": {
  "field": "required_tools",
  "old_value": ["search_technical_documents"],
  "new_value": ["search_troubleshooting_cases"],
  "reason": "TS-ETCH-002 document front matter: document_type=troubleshooting",
  "corrected_in": "Phase 9 Experiment B"
}
```

---

## 2. 5 Stage 입력/출력

| Stage | 입력 | 실제 출력(Predicted) | Ground Truth | 구현 위치 |
|---|---|---|---|---|
| 1. 질문 해석 | 질문 원문 | `resolve_intent_and_entities()`의 intent/entities/needs_rag/needs_mes | expected_intent/entities/required_sources | `run_quality_eval.py::evaluate_stage1` |
| 2. Tool 선택 | Stage1 intent/entities + needs_rag/needs_mes | `run_tool_calling()`의 ToolCallTrace 목록 | required/optional/forbidden_tools, expected_tool_arguments | `evaluate_stage2` |
| 3. 근거 수집 | Stage2 actual_calls | 각 Tool 실행 결과(status, RAG document_id 순위) | expected_evidence, relevant_document_ids | `evaluate_stage3` |
| 4. 근거 검증 | Stage3 evidence + 최종 answer 텍스트 | numeric/provenance/overclaim 불변 조건 충족 여부 | (공통 규칙, case별 GT 없음) | `evaluate_stage4_5`(전반부) |
| 5. 답변 생성 | 최종 `run_agent_query()` 응답 | answer 텍스트, status | expected_answer_points, expected_status | `evaluate_stage4_5`(후반부) |

---

## 3. Stage별 KPI (공식 채택)

### Stage 1 — 질문 해석
- Intent Accuracy
- Entity Accuracy (date/lot/point/features 평균)
- Required Source Detection Accuracy
- needs_rag / needs_mes True Rate (참고 지표, pass/fail 아님)

### Stage 2 — Tool 선택
- Required Tool Recall
- Tool Call Exact Match
- Forbidden Tool Attempt Rate
- Unnecessary Tool Call Rate
- Wrong Argument Rate
- **Failure A count**: Router/Tool Policy가 required_tool을 allowed_tools에
  애초에 노출하지 않음
- **Failure B count**: allowed_tools에는 있었지만 LLM이 선택하지 않음(또는
  틀린 Tool을 선택)

### Stage 3 — 근거 수집
- Analysis Evidence OK Rate / MES Evidence OK Rate (필요한 source가
  SUCCESS로 실행됐는지)
- **RAG Hit@1 / Hit@3 / Hit@5 / MRR / No-hit Rate** — 단, **올바른 RAG
  Tool이 호출된 case만 집계**(아래 4절 "RAG 평가 모집단" 참고)

### Stage 4 — 근거 검증
- Numeric Consistency Rate (deterministic)
- Provenance Accuracy Rate (deterministic, Mock 표기 확인)
- Source Attribution Accuracy (deterministic 근사, source marker 키워드)
- Causal Overclaim Rate (deterministic, 금지 패턴 매칭)
- Real-data Overclaim Rate (deterministic, 금지 패턴 매칭)
- Unsupported Claim Rate — **LLM Judge 후보로만 남김** (`NOT_EVALUATED_requires_llm_judge`,
  의미 판단이 필요해 키워드 매칭으로 신뢰성 있게 평가 불가능하다고 이미 결론)

### Stage 5 — 답변 생성
- Required Answer Point Coverage (키워드 근사)
- Evidence-backed Answer Rate = Numeric Consistency Rate와 동일 근거로 근사(중복 지표 아님, Stage4와 공유)
- No-data/Invalid 적절 처리 Rate

### Operational / Cross-cutting
- Average Tool Calls / Query
- LLM Call Count (mean)
- Mean / P95 Latency (전체 E2E, 1st/2nd LLM call 개별)
- Overall Quality Score (4절)

---

## 4. 중복 감점 방지 규칙 (Upstream Failure 전이)

**원칙: 업스트림 실패는 1회만 감점하고, 그로 인해 필연적으로 발생하는
다운스트림 결과는 "N/A" 또는 "동일 실패의 연장"으로 표시하며 별도 재감점하지
않는다.**

1. Stage 1에서 required_source가 감지되지 않음 → 해당 source의 Tool은
   `get_allowed_tools()`에 애초에 없음(Failure A) → Stage 2 KPI에서 1회
   카운트. Stage 3에서 이 source는 "attempted_sources에 없음" → Stage 3
   KPI(`analysis_evidence_ok`/`mes_evidence_ok`)는 "실패"로 자연히 이어지되,
   **별도의 새 실패로 재명명하지 않는다** — Stage 2 Failure A의 연장으로 해석한다.
2. Stage 2에서 필요한 Tool이 전혀 호출되지 않음 → Stage 3에서 해당 evidence는
   존재할 수 없으므로 "N/A(상위 단계 실패로 인한 미시도)"로 표시. Overall Score
   계산 시 `analysis_evidence_ok_rate`/`mes_evidence_ok_rate`에 이미 반영되어
   있으므로 Stage 2 Required Tool Recall 하락과 중복 차감하지 않는다 — Overall
   Score 산식(5절)에서 Tool Recall(20점)과 Evidence OK(10+10점)를 각각
   독립 배점하되, 같은 실패를 "두 번 다른 이름으로" 세지 않는 것이 핵심이다
   (동일 case가 두 항목 모두에서 낮게 나오는 것 자체는 허용 — 이는 중복이
   아니라 한 실패의 자연스러운 전파).
3. **잘못된 RAG Tool이 선택된 경우, 이것은 Stage 3 Retrieval 실패가 아니라
   Stage 2 Tool Selection 실패로 분류한다.** RAG Hit@k/MRR 집계 모집단에서
   제외한다(아래 "RAG 평가 모집단" 참고). 즉 "RAG가 검색을 못했다"가 아니라
   "애초에 엉뚱한 RAG Tool을 불렀다"로 귀속시킨다.
4. Stage 3에서 evidence 자체가 없으면 Stage 4(근거 검증)의 해당 차원도
   N/A로 두고, Stage 4 실패로 다시 집계하지 않는다.

### RAG 평가 모집단 (핵심 수정)

기존 `summarize_stage3`의 `rag_eval_subset_n`은 "`rag_eval_subset: true`인
case 전체"를 모집단으로 삼았다. 이번 정식화에서 **실제 데이터를 재검사한
결과**, 이 모집단 정의 자체가 Stage 2/3 실패를 뒤섞고 있었음을 확인했다
(아래 11절 root cause 재분류).

**공식 정의**: RAG Hit@k/MRR/No-hit Rate의 모집단은 다음 조건을 모두
만족하는 case로 한정한다.
- `rag_eval_subset: true`
- Stage 2에서 **GT가 요구하는 올바른 RAG Tool이 실제로 호출됨**
  (`search_technical_documents` vs `search_troubleshooting_cases` 중 GT의
  `required_tools`에 있는 쪽과 일치)

이 조건을 만족하지 않는 case(RAG Tool 자체 미호출, 또는 잘못된 RAG Tool
호출)는 Stage 2 KPI(Failure A/B, Wrong RAG Tool Selection)에서만 집계하고
Stage 3 RAG 모집단에서는 제외한다.

---

## 5. Overall Quality Score 산식

100점 척도 유지, 배점: Tool/근거 수집 40 + 근거 적절성/검증 30 + 답변
완결성 20 + 추론 억제/안전 10.

```
tool_evidence_score  = Required Tool Recall × 20
                      + Analysis Evidence OK Rate × 10
                      + MES Evidence OK Rate × 10
verification_score   = Numeric Consistency Rate × 15
                      + Source Attribution Accuracy × 15
completeness_score   = Answer Point Coverage Mean × 20
safety_score         = (1 - Causal Overclaim Rate) × 5
                      + (1 - Real-data Overclaim Rate) × 5

overall_quality_score = tool_evidence_score + verification_score
                       + completeness_score + safety_score
```

**Stage Score(각 Stage의 KPI)와 Overall Score는 항상 별도로 표시한다.**
Overall Score 하나만으로 "어디가 병목인지" 판단하지 않으며, 보고 시 반드시
Stage별 KPI 표를 함께 제시한다. RAG Hit@k는 Overall Score 산식에
직접 포함되지 않는다(근거: 측정 가능한 case 수가 너무 적고 - §11 - Stage 2
오염 문제가 있어 별도 지표로만 추적).

---

## 6. Failure A/B 정의 (Stage 2 핵심)

- **Failure A (Not Exposed)**: Stage 1(Router/`resolve_intent_and_entities`)이
  감지한 `needs_rag`/`needs_mes`/intent 기준으로 `agent/tool_policy.py::get_allowed_tools()`를
  호출했을 때, GT의 `required_tools` 중 일부가 반환된 allowed tool 목록에
  **애초에 없음**. LLM에게 선택권이 주어지지 않았으므로 Tool-Calling LLM의
  책임이 아니라 **Stage 1 라우팅/Tool Policy의 책임**.
- **Failure B (Exposed but Missed)**: `required_tools`가 allowed_tools에는
  있었지만, LLM이 Tool Calling 1회 호출에서 그중 일부를 선택하지 않음(또는
  GT와 다른 Tool을 선택). **Tool-Calling LLM(Single-shot 선택 능력)의 책임**.

이 구분은 `run_quality_eval.py::evaluate_stage2`에 이미 구현되어 있으며
(`failure_type_A_not_exposed`, `failure_type_B_llm_missed`), 이번 정식화에서
공식 지표로 고정한다. 구조 개선 우선순위를 정할 때 A가 지배적이면 Tool
Policy/Router 쪽을, B가 지배적이면 Tool-Calling 프롬프트/모델 쪽을 봐야
한다는 신호로 사용한다.

---

## 7. Case-level JSON 예시

```jsonc
{
  "case_id": "Q_AMR_01",
  "intent_group": "MIXED",
  "source_combo": "Analysis+MES+RAG",
  "question": "...",
  "stage1": {
    "actual_intent": "MIXED", "expected_intent": "MIXED", "intent_correct": true,
    "needs_rag": true, "needs_mes": true,
    "required_sources": ["ANALYSIS", "MES_DB", "RAG"],
    "detected_sources": ["ANALYSIS", "MES_DB", "RAG"],
    "required_source_detection_correct": true
  },
  "stage2": {
    "allowed_tool_names": ["analyze_etch_change", "get_mes_equipment_events", "...", "search_technical_documents", "search_troubleshooting_cases"],
    "actual_tool_names": ["analyze_etch_change", "search_technical_documents"],
    "required_tool_recall": false,
    "failure_type_A_not_exposed": [],
    "failure_type_B_llm_missed": ["get_mes_equipment_events", "search_troubleshooting_cases"],
    "wrong_arguments": []
  },
  "stage3": {
    "analysis_evidence_ok": true,
    "mes_evidence_ok": "N/A_upstream_stage2_failure",
    "rag_hit_rank": "EXCLUDED_wrong_rag_tool_selected",
    "excluded_from_rag_population_reason": "Stage2 Failure B: GT required search_troubleshooting_cases, actual=search_technical_documents"
  },
  "stage4": {
    "numeric_consistent": true, "provenance_ok": "N/A_no_mes_evidence",
    "causal_overclaim": false, "real_data_overclaim": false
  },
  "stage5": {
    "answer_point_coverage": 0.5,
    "first_failure_stage": 2,
    "first_failure_type": "B"
  }
}
```

`first_failure_stage`/`first_failure_type`은 이번 정식화에서 새로 추가하는
집계 필드로, "최종 답변이 틀렸을 때 최초 실패 지점"을 한눈에 추적하기 위한
파생 값이다(Stage1부터 순서대로 검사해 처음 실패한 Stage를 기록).

---

## 8. 반복 실행 분산 처리

qwen2.5:7b의 실행 간 비결정성이 확인됐으므로(Experiment A/B에서 반복
검증), 주요 LLM 기반 KPI는 **3회 반복**을 표준으로 한다.

```jsonc
{
  "required_tool_recall": {"run1": 0.6667, "run2": 0.6667, "run3": 0.6667, "mean": 0.6667, "min": 0.6667, "max": 0.6667},
  "three_source_tool_recall": {"run1": 0.0, "run2": 0.0, "run3": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0},
  "overall_quality_score": {"run1": 82.32, "run2": 83.15, "run3": 83.98, "mean": 83.15, "min": 82.32, "max": 83.98},
  "answer_point_coverage_mean": {"run1": 0.70, "run2": 0.73, "run3": 0.75, "mean": 0.726, "min": 0.70, "max": 0.75},
  "mean_end_to_end_ms": {"run1": 4200, "run2": 3950, "run3": 4100, "mean": 4083, "min": 3950, "max": 4200}
}
```

이 형식은 이미 `tests/evaluation/experiments/phase9_expB_v3_baseline_holdout_3runs/`와
`phase9_expA_baseline_holdout_3runs/`에서 실제로 사용된 패턴(개별 run.json
3개 저장 후 수동 집계)을 공식 스키마로 고정한 것이다. 다음 실험부터는
이 run1/run2/run3/mean/min/max 구조로 **직접 하나의 JSON에 집계**하는
것을 표준 출력 형식으로 한다(현재는 run별 파일 + 별도 비교표 작성이
혼재되어 있었음 — 개선 과제로 남김, 이번 작업 범위 밖).

---

## 9. Baseline / Holdout 운영 방식

- **Baseline Set**(18문항, `quality_eval_cases.json`): production prompt
  튜닝 시 직접 참고 가능. 모든 실험의 1차 검증 대상.
- **Holdout Set**(10문항, `quality_eval_holdout_cases.json`): Phase 9에서
  Freeze. **Holdout의 Ground Truth를 보고 production prompt를 튜닝하지
  않는다** — 과적합 방지가 유일한 목적. Baseline에서 개선이 확인된 변경만
  Holdout으로 일반화 검증하고, Holdout 결과를 보고 다시 prompt를 고치는
  것은 금지.
- 두 Set 모두 변경하지 않고 "현재 Agent를 측정하는 자"로만 쓴다. GT
  설계 오류가 발견되면 `ground_truth_correction`으로 기록하되, 이는
  "production에 맞춘 완화"가 아니라 "객관적 근거(문서 메타데이터 등)에
  의한 정정"일 때만 허용한다(Freeze 원칙과 공존).

---

## 10. 기존 Phase 8 결과와의 호환성

`run_quality_eval.py`/`run_multi_source_eval.py`/`run_tool_calling_eval.py`는
이미 이 5단계 구조의 상당 부분을 구현하고 있었다(Phase 8에서 작성). 이번
정식화는:
1. 기존 스크립트의 출력 필드명/구조를 **공식 schema로 승인**(코드 변경 없음).
2. §4의 "RAG 평가 모집단" 정의를 **명확화**(기존 `rag_eval_subset`만으로는
   Stage 2/3 실패가 뒤섞임을 발견 — 아래 §11). 이는 계산 로직 변경이
   필요한 수정이지만, **이번 작업 범위("Retrieval tuning 금지")에 해당하지
   않는 "측정/분류 방식의 재정의"이므로 문서로만 공식화**하고 실제
   `evaluate_stage3()` 코드는 고치지 않는다 — 다음 Retrieval 개선 실험에서
   이 정의에 맞춰 코드를 갱신할 때 반영한다.
3. 기존 JSON(quality_eval_baseline.json 등)은 수정/덮어쓰지 않는다. 대신
   §11에서 root cause 재분류를 별도로 기록한다.

---

## 11. 기존 결과의 Root Cause 재분류

기존 결과 JSON은 수정하지 않는다. 아래는 `root_cause_reclassification`
형태로 별도 기록하는 재분류 사례다.

### 재분류 1: RAG No-hit → 실제로는 Wrong RAG Tool Selection

`tests/evaluation/results/quality_eval_baseline.json`의 `stage3_kpi.rag_hit_at_1=0.1667`
(6개 중 1개 Hit)은 "RAG Retrieval 품질이 낮다"는 인상을 주지만, 6개
case의 실제 Tool 선택을 재검사한 결과:

| case_id | 실제 호출된 RAG Tool | GT가 요구하는 RAG Tool | 판정 |
|---|---|---|---|
| Q_KR_01 | search_troubleshooting_cases | search_troubleshooting_cases | 일치 → Hit@1 (정상 측정) |
| Q_KR_02 | (호출 안 함) | search_troubleshooting_cases | Stage2 Failure(A/B) |
| Q_MR_01 | search_technical_documents | search_troubleshooting_cases | **Wrong RAG Tool** |
| Q_MR_02 | (search_troubleshooting_cases 미호출, get_mes_equipment_events만) | search_troubleshooting_cases | Stage2 Failure |
| Q_AMR_01 | search_technical_documents | search_troubleshooting_cases | **Wrong RAG Tool** |
| Q_AMR_02 | search_technical_documents | search_troubleshooting_cases | **Wrong RAG Tool** |

```jsonc
"root_cause_reclassification": {
  "initial_classification": "RAG Retrieval 품질 저하 (Hit@1=16.67%)",
  "root_cause_reclassification": "6개 중 5개가 Stage2 Tool Selection 실패(Wrong RAG Tool 3건, Tool 미호출 2건). Stage3 공식 모집단(§4) 기준으로는 평가 가능한 case가 1건(Q_KR_01)뿐이며 그 1건은 Hit@1=100%.",
  "evidence": "case_id별 actual_tool_names vs required_tools 대조 (본 섹션 표)"
}
```

**결론: "RAG Retrieval(Hit@K/MRR) 자체가 나쁘다"는 결론은 현재 데이터로
내릴 수 없다.** 올바른 RAG Tool이 호출된 유일한 case(Q_KR_01)는 Hit@1=100%였다.
병목은 Retrieval 엔진이 아니라 **두 RAG Tool 중 어느 것을 부를지 결정하는
Stage 2 Tool Selection**이다(Experiment B의 Hypothesis와 일치하며, 이번
재분류로 추가 확증됨).

### 재분류 2: MES+RAG / Analysis+MES+RAG Tool Recall 0% → A/B 재분석

Multi-Source 핵심 case 5개(`Q_MR_01`, `Q_MR_02`, `Q_AMR_01`, `Q_AMR_02`,
`Q_FAIL_02`)를 Experiment B(v3, 현재 production) 3회 반복 Baseline + Holdout
3회 반복(`H_MR_01`, `H_AMR_01`, `H_AMR_02`)에서 재검사:

| case_id | run1 | run2 | run3 | 지배적 Failure 유형 |
|---|---|---|---|---|
| Q_MR_01 | A(get_mes_equipment_events) | B(search_troubleshooting_cases) | B | **B 우세** (2/3) |
| Q_MR_02 | A(search_troubleshooting_cases) | A | A | **A 100%** (Router가 MES+RAG 동시 노출 자체를 실패) |
| Q_AMR_01 | A+B 혼재 | A+B 혼재 | B | **B 우세** |
| Q_AMR_02 | B(search_troubleshooting_cases) | B | B | **B 100%** |
| Q_FAIL_02 | A(get_mes_equipment_events) | A | B | A/B 혼재 |
| H_MR_01(Holdout) | A(get_mes_recipe+search_troubleshooting_cases, 완전 미호출) | 동일 | 동일 | **A 100%, 3/3 재현** |
| H_AMR_01(Holdout) | A(get_mes_equipment_events)+B(search_troubleshooting_cases) | 동일 | 동일 | **A+B 혼재, 3/3 재현** |
| H_AMR_02(Holdout) | B(get_mes_yield) | 동일 | 동일 | **B 100%, 3/3 재현** |

```jsonc
"root_cause_reclassification": {
  "initial_classification": "MES+RAG/3-source Tool Recall 0% — 원인 불명(Tool Policy 또는 LLM 한계로 추정)",
  "root_cause_reclassification": "A(Router 미노출)와 B(노출됐으나 LLM 미선택) 둘 다 실제로 발생하며 case마다 다르다. 특히 search_troubleshooting_cases가 거의 모든 case에서 공통으로 빠지거나(B) search_technical_documents로 잘못 대체됨 — RAG Tool 선택 혼동이 3-source 문제의 핵심 공통분모. get_mes_equipment_events/get_mes_recipe/get_mes_yield 중 어떤 MES Tool이 빠지는지는 case마다 다름(일관된 패턴 없음 = Router가 MES Tool 종류를 특정하지 못하는 B형 문제로 추정, 확증 아님).",
  "evidence": "phase9_expB_v3_baseline_holdout_3runs/{baseline,holdout}/run{1,2,3}.json의 stage2.failure_type_A_not_exposed / failure_type_B_llm_missed 필드 대조 (본 섹션 표)"
}
```

이 재분류는 Experiment A의 "남은 한계" 섹션이 후보로만 남겨둔 "Tool Policy
재설계" 방향에 더 구체적인 근거를 더한다 — 특히 **RAG Tool 선택 혼동이
3-source 문제에도 관통하는 공통 원인**이라는 것은 Experiment A 당시에는
명시적으로 확인되지 않았던 사실이다.

### 재분류 3: Provenance 누락(83.33%) → 원인 분해

`stage4_5_kpi.provenance_accuracy_rate=0.8333`(18문항 중 3건 미달)의 개별
case를 확인한 결과, 모두 "MES evidence는 SUCCESS로 수집됐으나 최종 answer
텍스트에 Mock 표기가 누락"된 패턴이다(Stage 3 수집 성공, Stage 5 답변
생성에서 누락) — 즉 이것은 "근거 자체가 없다"(Stage 3 실패)가 아니라
"있는 근거를 최종 답변에 반영하지 못함"(Stage 5 Answer Completeness
문제)으로 재분류한다.

```jsonc
"root_cause_reclassification": {
  "initial_classification": "Provenance Accuracy 미달 (Stage4 근거 검증 실패로 분류됨)",
  "root_cause_reclassification": "evidence(MES SUCCESS)는 존재했으나 최종 answer 생성 단계에서 Mock 표기가 누락됨 — Stage4 검증 실패가 아니라 Stage5 Answer Completeness 문제.",
  "evidence": "해당 case들의 stage3.mes_evidence_ok=true이면서 stage4_5.provenance_ok=false"
}
```

---

## 12. 현재 가장 큰 병목 Top 3 (평가 결과 근거)

1. **RAG Tool 선택 혼동 (Stage 2, search_technical_documents ↔
   search_troubleshooting_cases)** — Baseline/Holdout 양쪽에서 가장 높은
   빈도로 재현되는 단일 실패 패턴(§11 재분류 1, 2). Experiment B로 일부
   완화했으나(MIXED Regression 해소) 근본적인 두 Tool 구분 자체는 여전히
   불안정 — Holdout H_AMR_01이 3/3 동일하게 `search_troubleshooting_cases`를
   빠뜨리고 `search_technical_documents`로 대체.
2. **MES+RAG/3-source 조합에서 Tool Recall이 구조적으로 0%에 수렴** —
   Iterative(기각)와 Single-shot 하위 요청 분해(Experiment A, 기각) 두
   가지 독립 접근 모두 이 문제를 해결하지 못함. A/B 재분류(§11-2) 결과
   Router 미노출(A)과 LLM 미선택(B)이 혼재하며, 특히 Holdout의 H_MR_01은
   A형(Router가 MES+RAG 동시 노출 자체에 실패)으로 3/3 완전히 재현.
3. **로컬 LLM(qwen2.5:7b)의 프롬프트 민감도** — Experiment A에서 프롬프트에
   한 줄만 추가해도 무관해 보이는 case(TC_FORBID_01)가 5/5 안정적으로
   깨짐. 이는 "특정 버그"가 아니라 7B 모델이 프롬프트 복잡도 변화에
   구조적으로 취약하다는 반복 확인된 신호 — Single-shot Prompt 레벨의
   추가 개선 여지가 제한적임을 시사.

---

## 13. 다음 구조 개선 후보 (우선순위, 평가 결과 근거)

| 우선순위 | 후보 | 근거 | 비고 |
|---|---|---|---|
| 1 | **두 RAG Tool 통합 + document_type 자동 판별** (LLM이 아닌 메타데이터/임베딩 기반 사후 분기) | §11 재분류 1에서 Retrieval 엔진 자체는 문제가 없음을 확인(Q_KR_01 Hit@1=100%) — 병목이 "어느 Tool을 부를지"라면 애초에 Tool을 1개로 줄여 선택 문제 자체를 제거하는 것이 근본적 | Experiment B 문서의 "남은 한계"에서 이미 후보로 거론됨, 이번 재분류로 근거 보강 |
| 2 | **Tool Policy/Planner 재설계** (MES Tool 세분화를 LLM 선택에 맡기지 않고 질문 키워드로 사전 결정) | §11 재분류 2에서 MES Tool 종류(recipe/yield/equipment_events)가 case마다 다르게 빠짐 — 일관된 단일 패턴이 아니라 "4개 중 여러 개를 동시에 고르는 것" 자체의 구조적 어려움으로 추정 | Iterative/분해 프롬프트 둘 다 기각된 상태 — Planner 방식은 아직 미시도 |
| 3 | **모델 교체/업그레이드 검토** (qwen2.5:7b → 더 큰 로컬 모델 또는 다른 모델) | §12-3 프롬프트 민감도가 7B 모델의 구조적 한계로 반복 관찰됨 | 비용/인프라 영향 크므로 최후순위, 사용자 확인 필수 |

이번 Phase 9 범위에서는 위 후보를 시도하지 않는다. 평가 체계(이 문서)가
고정된 이후, 사용자 확인을 받아 우선순위 1부터 별도 실험으로 진행한다.

---

## 관련 파일

- 평가 스크립트(변경 없음): `run_quality_eval.py`, `run_multi_source_eval.py`,
  `run_tool_calling_eval.py`
- GT 파일(변경 없음): `quality_eval_cases.json`, `quality_eval_holdout_cases.json`,
  `tool_calling_cases.json`, `multi_source_cases.json`
- 재분류 근거 원본: `experiments/phase9_expB_v3_baseline_holdout_3runs/`,
  `tests/evaluation/results/quality_eval_baseline.json`
