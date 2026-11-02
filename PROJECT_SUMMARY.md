# BOSCH Etch Intelligence — 프로젝트 종합 요약 (자소서/포트폴리오용)

> 이 문서는 `PROJECT_SUMMARY.md`(기술 아키텍처 문서)를 보완해, 자기소개서·포트폴리오
> 작성에 필요한 맥락(담당 범위, 의사결정 근거, 정량 성과, 실패한 시도, 협업 과정,
> 과장 주의사항)을 정리한 문서다. 실제 코드와 커밋 이력을 근거로 작성했으며,
> 코드에서 확인되지 않는 내용은 추정하지 않고 "확인 필요"로 표시했다.

---

## 1. 프로젝트 목적과 문제 정의

### 배경
반도체 Deep Silicon Etching(Bosch Process) 공정에서는 Wafer 1장당 89개 지점(Point)의
Etch Depth를 측정한다. 실제 현장에서 반복되는 질문은 다음과 같다.

- "오늘 이 지점 값이 왜 이렇게 나왔지?"
- "지난 Lot이랑 비교하면 얼마나 변했지?"
- "이 공정 변수를 조절하면 예측값이 얼마나 바뀔까?"
- "이런 현상이 발생했을 때 과거에는 어떻게 대응했지?"

이런 질문에 답하려면 현재는 (1) 실측 데이터 조회, (2) 모델 기반 원인 분석,
(3) 사내 문서/트러블슈팅 가이드 검색을 각각 다른 방식으로 수행해야 한다. 이 프로젝트는
이 세 가지를 하나의 서비스 안에서, 현장 사용자가 자연어로 질문하면 구조화된 근거와
함께 답을 받을 수 있도록 통합하는 것을 목표로 했다.

### 문제 정의를 좁힌 방식
처음부터 "공정을 최적화해주는 AI"를 만들겠다고 정의하지 않았다. 오히려 명시적으로
경계를 그었다.

- 이 서비스는 **Recipe 최적값을 추천하지 않는다.**
- **SHAP·Sensitivity 분석 결과를 물리적 인과관계로 설명하지 않는다.** "모델이 이 Feature에
  이렇게 반응했다"까지만 말하고, "그래서 이게 원인이다"라고 단정하지 않는다.
- History Explorer는 **실측값만** 다루고, 모델 예측과 절대 섞지 않는다.

이렇게 범위를 좁힌 이유는, 모델 해석 도구(SHAP/Sensitivity)가 인과관계 증명 도구가
아니라는 점을 정확히 알고 있었고, 실제 공정 엔지니어가 오독할 경우의 리스크(잘못된
Recipe 변경 등)를 서비스 설계 단계에서부터 차단하고 싶었기 때문이다. 이 원칙은
`PROJECT_SUMMARY.md` 7절에도 설계 원칙으로 명문화했고, LLM 프롬프트에도 강제 규칙으로
넣었다(5.4절 참고).

---

## 2. 데이터 구조와 규모

| 파일 | 내용 | 규모 |
|---|---|---|
| `data/wafer_feature_table.csv` | Wafer 단위 Process Feature | 96 rows × 74 feature 컬럼 |
| `data/Si_Oxide_etch_89_points.csv` | Point 단위 실측 `si_etch` | 88 wafer × 89 point = 7,832 rows |
| `data/Lot_status.xlsx` | Lot/Date 요약 정보 | 보조 참조용 |

- 두 파일은 `lot_number` + `wafer_number(=wafer_order)` 키로 merge된다.
- `wafer_feature_table.csv`의 `date_key` 컬럼이 10개 고유 날짜와 1:1 매핑됨을 직접
  데이터로 검증한 뒤, 별도 Lot-Date 매핑 테이블 없이 그대로 사용했다.
- 89-point 데이터에는 Point 번호 컬럼이 없어서, 모든 Wafer가 동일한 (X, Y) 그리드를
  공유한다는 사실을 확인한 뒤 `Y 내림차순 → X 오름차순` 정렬로 Point 01~89를 1회
  생성해 `artifacts/point_coordinate_map.csv`에 고정 저장했다(결정론적 매핑, 재실행해도
  항상 같은 결과).
- 모델 입력: Wafer-level Process Feature 74개 + Spatial Feature 3개(X, Y,
  radial_position) = 77개 후보 중 SHAP 기준 Top-20 Feature를 최종 사용.
- RAG 지식베이스: 자체 작성한 마크다운 문서 8건(BOSCH 공정/모델링 방법론 문서 2건 +
  Mock MES Knowledge Base 6건: Recipe 변경 가이드, Chamber Pressure Drift, Etch
  Non-uniformity 사례, RF Reflected Power 이상, Helium Backside Pressure Fault,
  장비 알람 대응 가이드), 헤딩 단위로 청킹해 117개 → 유효 80개 청크로 인덱싱.

---

## 3. 담당 범위

- **기획·EDA(탐색적 데이터 분석)**: 팀 공동 작업.
- **서비스 설계, 전체 코드 구현(Streamlit 3-Page 앱, 데이터 파이프라인, 모델 서빙,
  SHAP/Sensitivity 분석 로직, RAG 파이프라인, Intent Router, LLM 연동, 평가 스크립트
  등 리포지토리 내 모든 코드)**: 본인이 단독으로 담당.

> 자소서 작성 시 주의: "AI 서비스 전체를 설계·구현했다"는 사실에 근거하지만, 문제
> 정의·데이터 분석 단계는 팀 공동 성과이므로 "혼자 기획부터 다 했다"는 식으로
> 서술하지 않아야 한다(8절 참고).

---

## 4. 주요 의사결정과 선택 근거

### 4.1 Leave-One-Lot-Out(LOLO) 검증 채택
같은 Lot에 속한 여러 Wafer를 랜덤 분할로 Train/Test에 함께 넣으면, 같은 공정 조건에서
나온 Wafer끼리 정보가 새어 들어가는 data leakage가 발생한다. 이를 막기 위해 Lot 단위로
통째로 Train/Test를 분리하는 LOLO 방식을 채택했다. 실제로 랜덤 분할보다 성능이 낮게
나오지만(과적합이 아니라 정직한 일반화 성능이므로), 현장에 배포했을 때 신뢰할 수 있는
숫자를 우선했다.

### 4.2 Feature 개수: 77개 전체가 아닌 SHAP Top-20 사용
SHAP 분석으로 상위 20개 Feature만 사용한 모델이 77개 전체를 사용한 baseline보다 LOLO
기준 오차가 더 낮았다(아래 6절 정량 성과 참고). 불필요한 Feature가 오히려 노이즈로
작용해 일반화 성능을 떨어뜨린 것으로 판단, 최종 서비스 모델에는 Top-20만 사용했다.

### 4.3 SHAP 표시와 Sensitivity 조절 대상의 분리
- SHAP 기여도 표는 공간 Feature(X, Y, radial_position)를 포함한 Top-10 전체를
  그대로 보여준다. 위치 정보가 실제로 중요했다면 그 사실을 숨기지 않기 위함이다.
- 반면 Sensitivity 슬라이더로 조절 가능한 대상은 공간 Feature를 제외한 Process
  Feature Top-5로 제한했다. X/Y/radial_position은 "조절 가능한 공정 조건"이 아니라
  "Wafer 위치"이기 때문에, 이걸 슬라이더로 바꾸는 건 물리적으로 말이 안 되는
  조작이라고 판단했다.

### 4.4 Sensitivity는 한 번에 Feature 1개만 sweep
여러 Feature를 동시에 바꾸면 (1) Feature 간 interaction 효과 때문에 해석이 어려워지고,
(2) 실제 데이터에 없던 비현실적 조합이 만들어지며, (3) 어떤 Feature 때문에 예측이
바뀌었는지 불분명해진다. 이 세 가지 이유로 1-Feature-at-a-time 방식만 지원하기로
결정했다.

### 4.5 RAG보다 구조화 분석을 우선하는 라우팅 원칙
"왜?"라는 질문이 들어와도 date/point 같은 구체적 분석 대상이 있으면 곧바로 문서
검색(RAG)으로 보내지 않고, 먼저 실제 데이터 기반 구조화 분석(`CAUSE_EXPLAIN`)을
수행한다. RAG는 분석 대상이 없는 순수 개념/문서 질문에만 쓴다. LLM이 실제 계산 없이
"그럴듯한 이유"를 지어내는 것을 근본적으로 차단하기 위한 설계다.

### 4.6 Rule 기반 Router를 우선 구현하고, LLM 기반 구조화 Router는 별도 실험 계층으로 분리
초기에는 정규식/키워드 기반 Rule Router(`services/analyst/intent_router.py`)로
Intent를 분류했다. 이후 LangChain의 structured output을 활용해 LLM이 직접 Intent와
Entity를 추출하는 `agent/router.py`를 추가 구현하고, "LLM 결과를 실제 데이터 기준으로
검증 → 실패 시 기존 Rule Router로 fallback"하는 안전장치를 설계했다(자세한 내용은
5.2절, 실제 채택 여부는 7절 참고).

---

## 5. 실제 구현한 기능

### Phase 1 — History Explorer (`pages/1_History_Explorer.py`)
- 데이터에서 자동으로 로드한 10개 Date/Lot 중 최대 4개를 선택해 비교(5개 이상 선택 시
  경고 후 4개로 제한).
- Wafer 원형 경계 위에 실제 X/Y 좌표로 89개 Point를 overlay, 색상은 실측 `si_etch`.
- 여러 Lot 비교 시 **global min/max로 통일한 color scale**을 적용해 시각적 왜곡 방지.
- 특정 Point 선택 시 날짜별 추세 확인 — "특정 Wafer 실측값" / "전체 Wafer 평균±표준편차"
  두 가지 모드 제공.
- 실측값 표 CSV 다운로드 지원.

### Phase 2 — Feature Sensitivity Explorer (`pages/2_Feature_Sensitivity.py`)
- Date → Lot → Wafer → Point 순으로 baseline 샘플 선택. 미선택 Feature는 0/median으로
  대체하지 않고 baseline의 실제 값을 그대로 유지.
- XGBoost native `pred_contribs`로 local SHAP 계산(별도 배경 데이터셋 불필요, contribution
  합+bias가 실제 `model.predict()`와 정확히 일치함을 코드로 검증).
- 선택 Feature의 분포(min/P05/median/P95/max) 표시, 현재 값이 P05~P95를 벗어나면 경고.
- P05~P95 구간을 25개 grid point로 sweep한 Sensitivity Curve 시각화.
- 보조 기능: 선택 Feature 값을 Wafer 전체 89개 Point에 동일 적용해 재예측 →
  Baseline/Simulated/Difference Map 3종 비교(메인 기능이 아닌 버튼 클릭 시에만 노출).
- "SHAP/Sensitivity는 인과관계를 증명하지 않는다"는 disclaimer 상시 노출.

### Phase 3 — AI Process Analyst (`pages/3_AI_Assistant.py`, `services/analyst/*`, `rag/*`)
- 6개 Intent(`VALUE_LOOKUP`, `CHANGE_COMPARE`, `CAUSE_EXPLAIN`, `SENSITIVITY`,
  `KNOWLEDGE_RAG`, `MIXED`) 기반 질문 라우팅.
- "직전 available date"를 달력상 인접일이 아니라 **실제 데이터가 존재하는 날짜 중
  가장 최근 날짜**로 정의(예: 7/2, 7/5, 7/17 데이터가 있으면 7/17의 직전은 7/5).
- Wafer 미지정 질문은 Actual/SHAP 모두 Lot 내 전체 Wafer 평균으로 통일 처리.
- 구조화 분석 함수 계층(`entity_parser`, `intent_router`, `history_query`, `comparison`,
  `shap_analysis`, `sensitivity_analysis`, `point_change_analysis`, `dispatcher`,
  `result_formatter`) — 총 8개 모듈, 약 1,000줄.
- RAG: 마크다운 헤딩 단위 청킹, `paraphrase-multilingual-MiniLM-L12-v2` 임베딩 +
  ChromaDB 벡터 검색, 도메인 약어(LOLO/OES/SHAP/QC) 확장 질의, distance 임계값 기반
  무관 청크 자동 제외.
- 로컬 Ollama(`qwen2.5:7b`) 기반 LLM 응답 생성, 아래 가드레일을 코드로 강제:
  - 구조화 분석의 숫자만 사용하고 새로 계산하지 않도록 프롬프트에 명시
  - 질문에 언급된 Feature명이 RAG 청크 원문에 실제로 있는지 코드로 검증 후 없으면
    경고를 프롬프트에 추가(LLM이 없는 내용을 지어내지 못하게 하는 별도 가드레일)
  - disclaimer 문구가 LLM 출력에 없으면 코드로 강제 부착
- Chat UI: 질문 1건 → 구조화된 결과 화면 형태, 예시 질문 버튼 4개, "분석 상세 보기"
  expander에 Intent/Entity/SHAP 표/Sensitivity 결과/RAG 출처까지 전부 노출(발표 시
  즉시 근거 제시 가능하도록 설계).

---

## 6. 사용 기술

| 영역 | 기술 |
|---|---|
| 프론트엔드/서비스 프레임워크 | Streamlit (Multi-page App) |
| 모델링 | XGBoost (XGBRegressor), SHAP (XGBoost native `pred_contribs`) |
| 데이터 처리 | pandas, numpy |
| 시각화 | Plotly |
| RAG / 벡터 검색 | ChromaDB (PersistentClient), sentence-transformers
(`paraphrase-multilingual-MiniLM-L12-v2`) |
| LLM Orchestration | LangChain (`langchain`, `langchain-core`, `langchain-ollama`),
structured output (`with_structured_output`) |
| LLM 실행 환경 | Ollama 로컬 서빙, `qwen2.5:7b` |
| 문서 파싱 | PyYAML (front matter 파싱), 정규식 기반 마크다운 헤딩 분할 |
| 테스트/평가 | pytest, 자체 30문항 평가 데이터셋(`tests/evaluation_questions.json`) |

---

## 7. 모델/검증 방식

- **입력**: Wafer-level Process Feature + Spatial Feature(X, Y, radial_position) 중
  SHAP 기준 선정한 Top-20.
- **Target**: `si_etch` (Point 단위 실측 Etch Depth).
- **검증 방식**: Leave-One-Lot-Out(LOLO) — 같은 Lot의 Wafer가 Train/Test에 동시에
  섞이는 data leakage를 막기 위해 랜덤 분할 대신 채택(4.1절 근거).
- **최종 서비스 모델 하이퍼파라미터**: `n_estimators=400, max_depth=4,
  learning_rate=0.05, subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0`
  (`scripts/export_point_model.py`).
- **Intent Routing 검증**: LLM 기반 구조화 Router(`agent/router.py`)를
  `tests/test_router.py`로 자체 구축한 30문항 평가셋에 대해 정확도를 측정.
  (수치는 8절 참고)

---

## 8. 정량 성과

### 8.1 모델 예측 성능 (LOLO 기준)

| 구성 | Lot-macro Point MAE | Lot-macro Wafer MAE |
|---|---|---|
| SHAP Top-20 Feature (최종 채택) | **0.1483** | **0.1179** |
| Full 77 Feature (baseline) | 0.1675 | 0.1355 |

→ Feature 수를 77개에서 20개로 줄였음에도 Point MAE 11.5%, Wafer MAE 13.0% 개선.
(단, 이 수치는 프로젝트 내부 데이터셋 기준이며 절대적인 업계 벤치마크와 비교한
수치가 아님 — 8절 후반 "과장 주의" 참고)

### 8.2 LLM 기반 구조화 Router 평가 (`tests/router_eval_result.json`, 30문항)

| 지표 | 값 |
|---|---|
| Intent 분류 정확도 | 96.7% (29/30) |
| Entity 추출 정확도 | 96.7% (29/30) |
| Rule Router로의 Fallback 비율 | 10% (3/30) |

- 유일한 오분류 사례: 복합 질문("Point 8이 왜 이렇게 됐는지랑 LOLO가 왜 필요한지
  둘 다 설명해줘")에서 `MIXED`로 분류되어야 할 질문이 `CAUSE_EXPLAIN`으로만
  분류됨 — LLM이 두 가지 요구사항이 섞인 질문에서 RAG 요구를 놓친 케이스.
- Fallback 3건 중 2건은 "존재하지 않는 날짜"처럼 fallback이 설계 의도대로 정상
  작동한 케이스, 1건은 LLM이 언급한 Feature명을 실제 컬럼과 매칭하지 못해 안전하게
  RAG 경로로 전환된 케이스.

### 8.3 RAG 청킹 효율
- 원본 마크다운 청크 117개 중, 내용이 거의 없는 목차성 청크(40자 미만)를 필터링해
  유효 청크 80개만 인덱싱(약 31.6% 감소) — 검색 품질 저하를 막기 위한 전처리.

---

## 9. 실패하거나 버린 접근, 그리고 왜 버렸는지

### 9.1 LLM 기반 구조화 Router를 최종 UI에 통합하지 않음
가장 중요하게 정직하게 밝혀야 할 부분이다. LangChain structured output으로 LLM이
Intent/Entity를 직접 추출하고, 검증 실패 시 Rule Router로 fallback하는
`agent/router.py::route_question_structured()`를 구현하고 30문항 평가에서 Intent
정확도 96.7%까지 검증했다. 하지만 **실제 배포된 `pages/3_AI_Assistant.py`는 이
함수를 호출하지 않고, Rule 기반 `services/analyst/dispatcher.py::route_question()`을
직접 사용한다.**

즉, LLM 기반 라우팅은 "구현되고 평가까지 완료됐지만, 최종 서비스에는 아직 통합되지
않은 실험 계층"이다. 자소서에는 "LLM 기반 지능형 라우팅 계층을 구현하고 96.7% 정확도로
검증했다"까지는 사실에 부합하지만, "그 라우팅을 실서비스에 배포/적용했다"고 쓰면
과장이 된다(8절/10절에서 재차 강조).

### 9.2 Feature 값을 0/median으로 대체하는 What-if 시뮬레이션 방식
초기에 고려했으나 채택하지 않은 방식으로, Sensitivity 분석 시 선택하지 않은 Feature를
0이나 median 같은 임의값으로 채우는 접근이 있을 수 있었다. 이렇게 하면 실제로 존재한
적 없는 비현실적인 조합(예: 다른 모든 값은 median인데 하나만 극단값인 Wafer)이
만들어져 모델이 학습 데이터 분포 밖에서 예측하게 되고, 그 예측은 신뢰할 수 없다.
그래서 baseline은 항상 실제 관측된 샘플의 값을 사용하고, 그중 딱 1개 Feature만
바꾸는 방식으로 최종 설계했다(4.4절).

### 9.3 여러 Feature를 동시에 바꾸는 다변량 Sensitivity
직관적으로는 "여러 공정 변수를 한꺼번에 바꾸면 어떻게 되는지" 보여주는 기능이 더
유용해 보일 수 있다. 하지만 Feature 간 interaction 효과 때문에 "어떤 변수 때문에
예측이 바뀌었는지" 해석이 불가능해지고, 실제 데이터에 없는 조합을 만들어낼 위험이
커서 1-Feature-at-a-time 방식만 지원하기로 하고 다변량 버전은 구현하지 않았다.

### 9.4 Rule Router를 완전히 대체하는 방식이 아니라 fallback으로 유지
LLM 기반 Router를 만들면서 "LLM이 항상 맞다"고 가정하고 Rule Router를 없애는
선택지도 있었지만, LLM structured output은 프롬프트 인젝션이나 애매한 질문에서
문법적으로는 성공해도 내용이 틀릴 수 있다는 점(예: 존재하지 않는 날짜를 그럴듯하게
채워 넣는 경우)을 고려해 Rule Router를 항상 안전망으로 유지하는 hybrid 구조로
설계했다. LLM 결과에 대한 별도 검증 로직(`_validate_parsed_query`)까지 구현했다.

---

## 10. 협업 과정

- 문제 정의와 EDA는 팀원들과 공동으로 진행했다(팀 프로젝트).
- 이후 서비스 설계와 전체 구현(데이터 파이프라인, 모델 서빙, 3개 Streamlit 페이지,
  RAG, LLM 연동, 평가 스크립트)은 본인이 단독으로 담당했다.
- 구현은 3단계(Phase)로 나누어 진행했으며, **각 Phase가 완료된 뒤에만 다음 단계로
  넘어가는 원칙**을 지켰다: History Explorer 완성 전 Feature Sensitivity를 만들지
  않았고, Feature Sensitivity 완성 전 AI Assistant(RAG/LLM/UI)를 만들지 않았다.
  Phase 3(AI Process Analyst) 내부에서도 "챗봇 UI 먼저"가 아니라 **구조화 분석 함수
  계층 → RAG → LLM Response Generator → Chat UI** 순서로 4단계에 걸쳐 구현했다
  (LLM이 감으로 답하는 걸 막기 위해, UI보다 검증 가능한 계산 로직을 먼저 완성하는
  순서를 의도적으로 선택).
- Git 커밋 이력도 이 단계별 진행을 그대로 반영한다(Initial commit → LLM 래핑 →
  구조화 분석/Tool 계층 → LLM 기반 지능형 Routing 계층).

> "팀원과의 역할 분담/피드백 루프가 구체적으로 어떻게 이루어졌는지"(예: 코드 리뷰
> 방식, 정기 미팅 여부, 팀원이 EDA에서 도출한 인사이트가 Feature 선정에 어떻게
> 반영됐는지)는 git 이력만으로는 확인할 수 없는 부분이라 이 문서에는 포함하지
> 않았다. 자소서에서 협업 경험을 구체적으로 서술하려면 이 부분을 직접 채워 넣어야
> 한다.

---

## 11. 최종 산출물

- Streamlit 기반 3-Page 웹 서비스 (History Explorer / Feature Sensitivity Explorer /
  AI Process Analyst)
- 서비스용 XGBoost 모델 및 아티팩트 일체(`artifacts/point_model_xgb.json`,
  `feature_columns.json`, `feature_ranges.json`, `point_coordinate_map.csv`,
  `model_meta.json`, `deployment_training_meta.json`)를 생성하는 재현 가능한
  파이프라인(`scripts/export_point_model.py`)
- RAG 지식베이스(마크다운 문서 8건)와 이를 인덱싱하는 ChromaDB 기반 검색 시스템
- Rule 기반 Intent Router(운영 중) + LangChain LLM 기반 구조화 Router(실험/평가
  완료, 미배포) 두 계층
- 자체 구축한 30문항 평가 데이터셋과 평가 스크립트(`tests/`)
- 기술 아키텍처 문서(`PROJECT_SUMMARY.md`, `README.md`)

---

## 12. 아직 구현하지 않은 부분

- **LLM 기반 구조화 Router의 실서비스 통합** — 구현·평가는 완료됐으나
  `pages/3_AI_Assistant.py`에서 실제로 호출되지 않는다(9.1절).
- **다변량(여러 Feature 동시) Sensitivity 분석** — 의도적으로 범위에서 제외(9.3절).
- **Recipe 추천/자동 최적화 기능** — 처음부터 서비스 목적에서 명시적으로 제외(1절).
- **RAG 지식베이스의 실제 MES/사내 문서 연동** — 현재 `rag/docs/bosch_mes_mock_kb/`는
  실제 MES 데이터가 아닌 자체 작성한 Mock(가상) 문서로, 실제 현장 문서 연동은 되어
  있지 않다.
- **다중 사용자/인증/로깅 등 운영 환경 기능** — 로컬 실행을 전제로 한 MVP로, 배포
  환경에서 필요한 사용자 관리, 요청 로깅, 모니터링 등은 구현되지 않았다.
- **LLM 응답 품질에 대한 정량적 자동 평가** — 5.4절에서 언급한 응답 품질 기준(장황함,
  숫자 재계산 여부, MIXED 질문 처리 등)은 수동 점검 기준으로 존재하지만, Router
  평가처럼 수치화된 자동 평가 파이프라인은 구축되어 있지 않다.

---

## 13. 자소서에서 과장하면 안 되는 부분

실제 코드와 커밋 이력을 근거로, 다음 표현들은 사실과 다르게 읽힐 위험이 있어
피해야 한다.

1. **"LLM 기반 지능형 라우팅을 서비스에 적용했다" (X)**
   → 정확한 표현: "LLM 기반 구조화 라우팅 계층을 설계·구현하고 자체 평가셋으로
   Intent 정확도 96.7%를 검증했다. 다만 최종 서비스에는 Rule 기반 라우터가
   운영 중이며, LLM 기반 라우터는 fallback 안전장치까지 포함해 구현을 완료한
   상태다." (9.1절 참고)

2. **"프로젝트를 처음부터 끝까지 혼자 기획하고 구현했다" (X)**
   → 정확한 표현: "문제 정의와 EDA는 팀과 공동으로 수행했고, 서비스 설계와 전체
   코드 구현은 본인이 담당했다."

3. **"실제 반도체 공정 데이터를 기반으로 현업에 배포했다" (X, 근거 없음)**
   → 이 프로젝트는 로컬 Streamlit MVP이며, 실제 운영 배포·현업 사용 여부는
   리포지토리 내에서 확인되지 않는다. "배포", "실사용", "현업 적용"이라는 표현은
   실제로 그런 사실이 있을 때만 사용해야 한다.

4. **"RAG 지식베이스가 실제 MES 문서를 연동한다" (X)**
   → `rag/docs/bosch_mes_mock_kb/`는 자체 제작한 Mock(가상) 문서다. "실제 MES
   연동"이 아니라 "MES 스타일의 Mock Knowledge Base를 자체 구축해 RAG 파이프라인을
   검증했다"고 표현해야 정확하다.

5. **"모델 정확도 개선율 XX%" 같은 수치를 업계 평균이나 타사 대비 성과처럼
   서술하는 것 (X)**
   → 8.1절의 11.5%/13.0% 개선은 **이 프로젝트 내부에서 Full-Feature baseline
   대비 SHAP Top-20 모델의 상대적 개선**이며, 외부 벤치마크나 업계 표준과 비교한
   수치가 아니다.

6. **"SHAP/Sensitivity 분석으로 공정 이상의 원인을 규명했다" (X)**
   → 프로젝트 설계 원칙 자체가 "모델 기여도를 보여줄 뿐 인과관계를 증명하지
   않는다"이다(1절, 4.3절). "원인을 규명/증명했다"는 표현은 이 프로젝트의 핵심
   설계 철학과 정면으로 배치되므로 반드시 피해야 한다. "모델이 어떤 Feature에
   민감하게 반응하는지 정량적으로 분석하는 도구를 구현했다" 정도가 정확한 표현이다.

7. **Router 평가 30문항을 "대규모 검증"처럼 표현하는 것 (X)**
   → 30문항은 자체 제작한 소규모 평가셋이다. "체계적인 자체 평가 프로세스를
   구축하고 96.7% 정확도를 확인했다"까지는 정확하지만, 표본 크기를 숨기고
   "대규모 검증을 거쳤다"고 쓰면 과장이다.
