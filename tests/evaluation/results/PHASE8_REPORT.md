# V4 Phase 8 — Agent Quality Evaluation & Dashboard Baseline

**목적**: 품질을 개선하지 않고, 현재 Agent를 5단계(질문 해석 → Tool 선택 → 근거 수집 → 근거 검증 → 답변 생성)로 분해해 Ground Truth 기반으로 어느 단계가 실제 병목인지 재현 가능하게 측정한다.

**결과 파일**: `tests/evaluation/quality_eval_cases.json`(평가 데이터), `tests/evaluation/run_quality_eval.py`(평가 엔진, production 코드 미수정), `tests/evaluation/results/quality_eval_baseline.json`(Baseline 수치, 이 보고서의 1차 출처).

---

## 1. 평가셋 규모와 구성

총 **18개 case**. 기존 Router 30문항 / Tool Calling 15문항 / Multi-Source 15문항과는 별도로, 5-Stage 통합 Ground Truth로 새로 정의했다(평가 데이터와 production prompt는 분리되어 있음 — Ground Truth는 `quality_eval_cases.json`에만 존재하고 `agent/prompts.py` 등 production 코드에는 어떤 평가 문항도 포함되지 않음).

| intent_group | source_combo | case 수 |
|---|---|---|
| VALUE_LOOKUP | Analysis only | 2 |
| CHANGE_COMPARE | Analysis only | 1 |
| CAUSE_EXPLAIN | Analysis only | 1 |
| SENSITIVITY | Analysis only | 1 |
| KNOWLEDGE_RAG | RAG only | 2 |
| MES_LOOKUP | MES only | 2 |
| MIXED | Analysis+MES | 2 |
| MIXED | MES+RAG | 2 |
| MIXED | Analysis+MES+RAG | 2 |
| MIXED(Failure Injection) | Analysis+MES / MES+RAG / (라우팅 실패) | 3 |

각 case는 `case_id, question, expected_intent, expected_entities, required_sources, required_tools, optional_tools, forbidden_tools, expected_tool_arguments, expected_evidence, expected_answer_points, forbidden_claims, expected_status`를 포함하며, RAG 평가가 가능한 6개 case는 `relevant_document_ids`를 추가로 가진 `rag_eval_subset`으로 별도 표시했다(RAG Ground Truth 전체 문서 커버리지가 부족하므로 평가 가능한 문항만 subset으로 명시).

## 2. 5-Stage 평가 정의

| Stage | 측정 내용 | 산출 방법 |
|---|---|---|
| 1. 질문 해석 | Intent/Entity/Source Detection 정확도 | `resolve_intent_and_entities()` 1회 호출, Ground Truth와 비교 |
| 2. Tool 선택 | 필요한 Tool을 올바르게 호출했는가 | `agent.tool_policy.get_allowed_tools()` + `run_tool_calling()` 실행, 실패를 A(Router 미노출)/B(LLM 오선택)로 분리 |
| 3. 근거 수집 | ANALYSIS/MES_DB 반환 여부, RAG Hit@k/MRR | RAG는 LLM이 생성한 실제 query/top_k로 Tool을 재현 호출(production 미수정)해 전체 document_id 순위를 얻어 계산 |
| 4. 근거 검증 | 수치 일치, provenance, 추론 억제 | `run_agent_query()` 전체를 독립적으로 재실행한 답변 텍스트에 대해 deterministic 패턴 검사 |
| 5. 답변 생성 | 필수 답변 포인트 커버리지 | Ground Truth `expected_answer_points`와 느슨한 키워드 매칭 |

Stage 1/2는 production의 개별 함수를 직접 호출해 측정하고, Stage 4/5는 `run_agent_query()` 전체를 **독립적으로 재실행**해 측정한다 — 이는 설계상 의도된 중복이며(Stage1/2 측정값과 실제 production 동작이 서로 다른 LLM 샘플링 결과일 수 있음을 인정), 이로 인해 case당 최대 6~7회의 LLM 호출이 발생해 전체 실행 시간이 길어졌다(18 case, mean end-to-end 20.5초, 총 실행 시간 수십 분 — 로컬 Ollama qwen2.5:7b CPU 추론 특성상 불가피).

## 3. Stage별 KPI 및 전체 결과

### Stage 1 — 질문 해석

| KPI | 값 |
|---|---|
| Intent Accuracy | **94.44%** (17/18) |
| Entity Accuracy (mean) | **73.81%** |
| Required Source Detection Accuracy | **88.89%** (16/18) |
| needs_rag=True rate | 44.44% |
| needs_mes=True rate | 33.33% |

### Stage 2 — Tool 선택 (핵심: Failure Type A/B 분리)

| KPI | 값 |
|---|---|
| Required Tool Recall | **77.78%** (14/18) |
| Tool Call Exact Match | 77.78% |
| Forbidden Tool Attempt Rate | 11.11% (2/18) |
| Unnecessary Tool Call Rate | 11.11% |
| Wrong Argument Rate | **0.00%** |
| **Failure Type A** (Router가 애초에 Tool을 노출 안 함) | **2건** |
| **Failure Type B** (노출됐지만 LLM이 잘못 선택) | **4건** |

→ **Tool Selection 실패는 Router 문제보다 Tool-Calling LLM 자체의 선택 실패(B)가 2배 많다.** Phase 7에서 가정했던 "Router 다중 필드 추출이 병목"이라는 전제는 Stage 2 수치로는 뒤집힌다 — 특히 Analysis+MES+RAG 3-source 조합에서 집중적으로 발생(아래 4절 참조).

### Stage 3 — 근거 수집

| KPI | 값 |
|---|---|
| Analysis Evidence OK Rate | 94.44% |
| MES Evidence OK Rate | 83.33% |
| RAG eval subset n | 6 |
| **RAG Hit@1 / Hit@3 / Hit@5** | **16.67%** (1/6, 전부 동일 — 1위 안에서 찾으면 그 이상 늘어도 추가 적중 없음) |
| RAG MRR | 0.1667 |
| **RAG No-hit Rate** | **83.33%** (5/6) |

→ **RAG 검색이 이번 평가에서 가장 약한 Stage다.** 6개 평가 가능 case 중 5개가 관련 문서를 top-5에서도 찾지 못했다. 대표 사례: `Q_KR_01`("Chamber Pressure Drift는 어떤 증상이야?")에서 관련 문서(`TS-ETCH-002`)가 top-5 안에 없고 `CR-ETCH-001`과 document_id가 빈 문자열인 비관련 문서만 반환됨.

### Stage 4/5 — 근거 검증 & 답변 생성

| KPI | 값 |
|---|---|
| Numeric Consistency Rate | 94.44% |
| Provenance Accuracy Rate | 83.33% |
| Causal Overclaim Rate | **0.00%** |
| Real-data Overclaim Rate | **0.00%** |
| Source Attribution Accuracy | 83.33% |
| Answer Point Coverage (mean) | 68.52% |
| No-data 적절 처리 Rate | 94.44% |

→ 추론 억제(SHAP/Mock 이벤트를 물리적 인과/실제 운영 데이터로 단정)는 **이번 18 case에서는 0건** — 안전성 측면은 양호. Answer Point Coverage(68.52%)가 가장 낮은 Stage 5 지표로, "필요한 내용을 빠짐없이 답했는가" 기준에서 개선 여지가 있다.

### Overall Quality Score

| 구성 | 배점 | 획득 |
|---|---|---|
| Tool/근거 수집 | 40 | **33.33** |
| 근거 적절성/검증 | 30 | **26.67** |
| 답변 완결성 | 20 | **13.70** |
| 추론 억제/안전 | 10 | **10.00** |
| **합계** | **100** | **83.70** |

점수 산식은 업스트림 실패를 다운스트림에서 중복 패널티하지 않도록 설계했다 — 예: Router가 MES source를 놓쳐 Tool이 노출되지 않은 경우(Failure A) Stage 2에서 1회만 기록되고, 그로 인해 Stage 3/4/5에서 해당 evidence가 없는 것은 별도의 독립 실패로 재계산하지 않는다.

## 4. Intent별 결과

| Intent | Intent Acc | Tool Recall | Answer Coverage |
|---|---|---|---|
| VALUE_LOOKUP | 100% | 100% | 50%(1건은 의도적 invalid-point case) |
| CHANGE_COMPARE | 100% | 100% | 100% |
| CAUSE_EXPLAIN | 100% | 100% | 50% |
| SENSITIVITY | 100% | 100% | 100% |
| KNOWLEDGE_RAG | 100% | 100% | 100%(단 RAG hit은 0%) |
| MES_LOOKUP | 100% | 100% | 50% |
| MIXED | 87.5% | 62.5% | 72.9% |
| UNKNOWN(Failure Injection) | 100% | 0%(의도된 라우팅 실패 case) | - |

→ **단일 Source Intent(VALUE_LOOKUP/CHANGE_COMPARE/CAUSE_EXPLAIN/SENSITIVITY/MES_LOOKUP)는 Tool Recall 100%.** 실패는 전부 **MIXED(다중 source) 질문에 집중**되어 있다.

## 5. Source 조합별 결과

| Source Combo | Tool Recall | RAG Hit@1 | Answer Coverage |
|---|---|---|---|
| Analysis only | 100% | - | 70% |
| RAG only | 100% | 0%(2 case 중 0) | 100% |
| MES only | 100% | - | 50% |
| Analysis+MES | 75% | - | 33.3% |
| MES+RAG | 66.7% | 50%(2 case 중 1) | 100% |
| **Analysis+MES+RAG** | **0%** | 0%(2 case 중 0) | 75% |

→ **Source 조합이 많아질수록 Tool Recall이 급격히 떨어진다.** Analysis+MES+RAG(3-source) 조합은 Tool Recall 0%로 완전히 실패했다 — 이는 사용자가 사전에 가정했던 "다중 필드 추출 병목"과 일치하는 유일한 구간이며, 2-source 이하에서는 뚜렷하지 않다.

## 6. Router→Tool 실패 전이 분석 (Failure A vs B)

| case_id | source_combo | Failure A(Router 미노출) | Failure B(LLM 오선택) |
|---|---|---|---|
| Q_MR_02 | MES+RAG | `search_troubleshooting_cases` | - |
| Q_AMR_01 | Analysis+MES+RAG | `get_mes_equipment_events` | `search_troubleshooting_cases` |
| Q_AMR_02 | Analysis+MES+RAG | - | `analyze_etch_change`, `get_mes_equipment_events`, `search_troubleshooting_cases` |

- **Failure A 총 2건**: Router(`needs_rag`/`needs_mes` 판단)가 다중 source 질문에서 일부 source를 놓쳐 해당 Tool이 `allowed_tools`에 애초에 노출되지 않음.
- **Failure B 총 4건**: `allowed_tools`에 필요한 Tool이 있었음에도 Tool-Calling LLM이 선택하지 않음. `Q_AMR_02`가 특히 심각 — 7개 Tool이 모두 노출됐는데 `get_mes_lot_summary` 하나만 호출하고 나머지 3개(`analyze_etch_change`, `get_mes_equipment_events`, `search_troubleshooting_cases`)를 모두 놓쳤으며, 동시에 `forbidden_tool_call_attempted=True`(불필요한 Tool 호출도 발생)로 **ERROR** 상태로 끝났다.

→ **결론: 3-source 혼합 질문에서는 Router의 source 판단 실패(A)보다, 노출된 Tool 중 일부만 선택하는 Tool-Calling LLM 자체의 한계(B)가 더 크고 빈번한 병목이다.** Phase 7의 "Router 병목" 가정은 2-source 이하에서는 근거가 약하고, 3-source 조합에서만 일부 재현되나 그 경우에도 B가 A보다 2배 많다.

## 7. RAG Retrieval 지표 (재확인)

- `rag_eval_subset`: 6 case (KNOWLEDGE_RAG 2, MES+RAG 2, Analysis+MES+RAG 2)
- Hit@1=Hit@3=Hit@5=16.67%, MRR=0.1667, No-hit=83.33%
- 대표 No-hit case: `Q_KR_01`(Chamber Pressure Drift 질문, 관련 문서 `TS-ETCH-002`가 top-5 밖), `Q_AMR_01`/`Q_AMR_02`(LLM이 RAG query에 중국어를 혼입한 사례 포함 — `'Lot 3 设备事件'`, `agent/prompts.py` 규칙 7 "한국어 필드 값만 사용"을 어긴 실제 production 품질 이슈)
- 유일한 Hit 사례: MES+RAG 조합 중 1건(50%)

## 8. 근거 검증/추론 억제 결과

- Causal Overclaim 0건, Real-data Overclaim 0건 — SHAP을 물리적 인과로 단정하거나 Mock MES를 실제 운영 데이터처럼 서술한 사례는 18 case 중 없음. Mock 이벤트 서술 시 "Mock MES 데이터에 따르면"으로 명시하는 패턴이 지속 관찰됨(`Q_MR_02` 등).
- Provenance Accuracy 83.33%, Source Attribution Accuracy 83.33% — Analysis+MES 조합에서 특히 낮음(50%). `Q_AM_01`/`Q_AM_02`가 PARTIAL_SUCCESS로, 일부 source의 provenance 표기가 누락됨.
- Numeric Consistency 94.44% — 유일한 불일치: `Q_CC_01`에서 delta=0.4274인데 "+1.00%"로 서술(실제 percent_delta와 소수점 표현 불일치, LLM 생성 답변의 arithmetic 오차).
- `unsupported_claim_rate`는 deterministic evaluator로 판단 불가(`"NOT_EVALUATED_requires_llm_judge"`로 전 case 표시) — Phase 9 이후 LLM judge 도입이 필요한 항목으로 분리해 둠.

## 9. 답변 완결성 결과

- Answer Point Coverage mean 68.52%, No-data 적절 처리 94.44%(17/18).
- 가장 낮은 case: `Q_VL_02`(Point 99, 의도적으로 존재하지 않는 Point — coverage 0%, "존재하지 않는 Point/날짜라는 사실 전달"을 answer가 명시적으로 언급하지 않음), `Q_AM_01`(coverage 33.3%대, Analysis+MES 조합에서 요구된 포인트 중 일부만 답변에 포함).
- `Q_CE_01`(CAUSE_EXPLAIN)은 coverage 50% — SHAP feature는 언급했지만 실측 delta 수치(+0.4518)를 answer 텍스트에 명시하지 않음.

## 10. Latency / LLM Call Count (Operational KPI, 품질 점수와 분리)

| 지표 | 값 |
|---|---|
| Mean End-to-End | 20,530.9 ms |
| P95 End-to-End | 40,391.9 ms |

Case별 LLM 호출 수는 Stage2 `llm_call_stats.llm_call_count`(최대 2) + Stage4/5 재실행(최대 3) 구조로 case당 최대 5회(Stage1 1회 별도 집계). KNOWLEDGE_RAG 중 Rule Fallback 경로를 타는 case(`Q_KR_02`)는 구조화 경로가 아니라 `structured_path_ms` 비중이 낮고 `retrieval_ms`/`generation_ms` 중심으로 latency가 분산됨. CAUSE_EXPLAIN/SENSITIVITY(`Q_CE_01` 26.8초, `Q_SN_01` 22.4초)가 단일-source 중 가장 느림 — `second_call_ms`(Tool 선택 2차 호출)가 9~12초대로 가장 큰 비중을 차지.

## 11. Top Failure Types (빈도순)

1. **MIXED 3-source(Analysis+MES+RAG) Tool Selection 실패** — 2/2 case 모두 Tool Recall 0% 또는 대부분 미호출. 가장 심각하고 집중된 병목.
2. **RAG No-hit** — 6개 평가 가능 case 중 5개. 검색 품질 문제(쿼리 생성 언어 혼입 포함).
3. **Forbidden/Unnecessary Tool Call** — 2/18(11.11%), 전부 MES+RAG 이상 조합에서 발생.
4. **Provenance/Source Attribution 누락** — Analysis+MES 조합에서 집중(50%).
5. **Numeric 소수점 표현 불일치** — 1건(`Q_CC_01`), 경미.

## 12. 대표 PASS/FAIL Case

**PASS (대표)**: `Q_SN_01`(SENSITIVITY, Analysis only) — Intent/Entity/Tool 전부 정확, P05~P95 구간 수치까지 정확히 인용, 추론 억제 문구 포함. Coverage 100%.

**FAIL (대표)**: `Q_AMR_02`("8월 5일 Point 3 변화를 분석하고, Lot 7 설비 이벤트와 Helium Backside 문서까지 같이 봐줘") — Router는 needs_rag/needs_mes를 모두 올바르게 True로 판단해 7개 Tool을 전부 노출했음에도, Tool-Calling LLM이 `get_mes_lot_summary` 하나만 호출하고 요청된 3가지 분석(Analysis/설비 이벤트/문서 검색) 중 2가지를 완전히 누락, 동시에 불필요한 Tool 호출도 발생해 최종 status가 ERROR로 종료됨. **순수 Tool-Calling LLM의 다중 Tool 선택 실패(Failure B)의 교과서적 사례.**

## 13. Phase 9에서 우선 개선할 병목 순위

1. **(최우선) 3-source Tool Selection 실패(Failure B 중심)** — Analysis+MES+RAG 조합에서 Tool Recall 0%. Tool-Calling 프롬프트/스키마 설계 또는 다중 Tool 호출을 유도하는 전략 필요. Phase 7 가정과 달리 Router보다 Tool-Calling LLM 쪽 개선이 우선.
2. **RAG 검색 품질(No-hit 83%)** — 쿼리 생성 언어 혼입(중국어) 방지 및 임베딩/검색 파라미터 재검토. Tool-Calling보다는 RAG retrieval 자체의 문제로 보임.
3. **Analysis+MES 조합의 Provenance/Source Attribution(50%)** — 두 source를 섞어 답변할 때 provenance 표기 규칙 강화.
4. **Answer Point Coverage(68.5%)** — 특히 CAUSE_EXPLAIN에서 실측 delta 수치를 답변에 항상 포함하도록.
5. **(낮은 우선순위) Router의 다중 field entity accuracy(73.81%)** — 체감 영향은 있으나 Tool Recall에 직접적 영향은 2-source 이하에서는 제한적.

이번 Phase에서는 Ground Truth를 production behavior에 맞춰 느슨하게 수정하지 않았다 — 모든 수정은 평가 스크립트 자체의 버그(RAG document_id truncate, MES_LOOKUP Rule Fallback 예외 미반영)에 한정되었고, Ground Truth 문항/기준은 변경하지 않았다.

## 14. 기존 Regression 결과

이번 Phase 8은 기존 V1/V4 Regression 테스트(Router 30문항, Tool Calling 15문항, Multi-Source 15문항)를 재실행하지 않았다 — Phase 8의 Ground Truth가 이들을 샘플링해 재사용했을 뿐, 전체 재확인은 범위 밖으로 두었다. 필요 시 별도 요청으로 재실행 가능.

---

**다음 단계 확인**: Phase 9에서 위 순위대로(3-source Tool Selection → RAG 검색 품질 → Provenance → Answer Coverage) 개선을 진행할지, 또는 순서를 조정할지 결정이 필요합니다.
