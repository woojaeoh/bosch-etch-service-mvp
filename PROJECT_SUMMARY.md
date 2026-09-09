# BOSCH Etch Intelligence — 프로젝트 요약

## 1. 프로젝트 개요

BOSCH Deep Silicon Etching 공정에서 수집된 88개 Wafer, Wafer당 89개 Point 측정 데이터를
기반으로, 제조 현장 사용자가 다음 세 가지를 직접 수행할 수 있는 Manufacturing AI 분석
서비스를 Streamlit으로 구축했다.

1. 과거 실제 측정 데이터를 탐색한다 (History Explorer)
2. 특정 지점의 예측에 어떤 공정 변수가 기여했는지, 그 변수가 실제 관측 범위 내에서
   변화할 때 모델 예측이 얼마나 민감하게 반응하는지 확인한다 (Feature Sensitivity Explorer)
3. 위 분석 결과와 공정/모델링 문서를 근거로 자연어 질문에 답하는 AI Assistant를 사용한다
   (AI Process Analyst)

서비스의 핵심 메시지는 다음과 같다.

> 과거 Wafer의 실제 89-point Etch Depth 분포를 탐색하고, 변화가 발생한 위치의 모델 기여
> Feature를 확인하며, 관심 Process Feature를 조절했을 때 Etch Depth가 어떻게 달라지는지
> What-if 방식으로 확인할 수 있는 서비스.

전체 구현은 3단계(Phase)로 나누어 순차적으로 진행했으며, 각 Phase가 완료된 뒤에만
다음 단계로 넘어가는 원칙을 지켰다.

```text
Phase 1  History Explorer
   ↓
Phase 2  Feature Sensitivity Explorer
   ↓
Phase 3  AI Process Analyst (구조화 분석 함수 → RAG → LLM → Chat UI)
```

---

## 2. 데이터 및 모델 기반

### 2.1 원본 데이터

| 파일 | 내용 |
|---|---|
| `data/wafer_feature_table.csv` | Wafer 단위 74개 Process Feature (96 rows) |
| `data/Si_Oxide_etch_89_points.csv` | Point 단위 실측 `si_etch` (88 wafer × 89 point = 7,832 rows) |
| `data/Lot_status.xlsx` | Lot/Date 요약 정보 |

두 파일은 `lot_number` + `wafer_number(=wafer_order)` 키로 merge되며, `wafer_feature_table.csv`의
`date_key` 컬럼이 10개 고유 날짜와 1:1 매핑됨을 실제 데이터로 검증해 별도 Lot-Date 매핑 없이
그대로 사용했다.

### 2.2 Point 좌표 → Point ID 결정론적 매핑

89-point 데이터에는 Point 번호 컬럼이 없었다. 모든 Wafer가 동일한 89개 (X, Y) 그리드를
공유한다는 사실을 확인한 뒤, `Y 내림차순 → X 오름차순` 정렬 순서로 `Point 01 ~ Point 89`를
1회 생성해 `artifacts/point_coordinate_map.csv`에 고정 저장했다. 이후 실행에서도 동일한 매핑이
재사용되도록 했다.

### 2.3 모델

- 입력: Wafer-level Process Feature 74개 + Spatial Feature 3개(X, Y, radial_position) = 77개
- 서비스용 모델은 SHAP 분석으로 선정한 **Top-20 Feature**만 사용하는 XGBoost Regressor
- Target: `si_etch` (Point 단위 실측 Etch Depth)
- Validation: Leave-One-Lot-Out (LOLO) — 같은 Lot의 Wafer가 Train/Test에 동시에 섞이는
  data leakage를 방지하기 위해 랜덤 분할 대신 채택
- 모델 성능 (LOLO 기준)
  - SHAP Top-20: Lot-macro Point MAE 0.1483 / Wafer MAE 0.1179
  - Full 77 Feature baseline: Lot-macro Point MAE 0.1675 / Wafer MAE 0.1355
- `scripts/export_point_model.py`가 원본 CSV로부터 학습 데이터셋을 구성하고, 최종 모델
  (`point_model_xgb.json`)과 함께 각 Feature의 분포 통계(`min/p05/median/p95/max`)를
  `feature_ranges.json`으로 저장한다.

---

## 3. Phase 1 — History Explorer

### 목적

모델을 돌리기 전에 먼저 실제 제조 이력에서 Etch Depth가 어떻게 분포하고 변해왔는지
탐색할 수 있게 한다. 이 화면은 모델 예측이 아니라 **실측값만** 다룬다.

### 구현 내용

- 10개 Date/Lot을 데이터에서 자동 로드 (하드코딩 없음)
- 최대 4개 Date/Lot을 선택해 비교 (5개 이상 선택 시 경고 후 4개로 제한)
- Wafer 원형 경계 위에 실제 X/Y 좌표로 89개 Point를 overlay, 색상은 실측 `si_etch`
- **여러 Lot을 비교할 때 global min/max로 계산한 동일 color scale**을 모든 Wafer Map에 적용해
  Lot 간 시각적 비교가 왜곡되지 않도록 함
- 선택한 Point는 marker outline으로 강조 표시
- 실측값 표 (CSV 다운로드 지원)
- 특정 Point를 선택하면 날짜별 추세를 확인 — "특정 Wafer" 모드(해당 Wafer의 실측값)와
  "전체 Wafer 평균 ± 표준편차" 모드 두 가지 제공

### 주요 파일

`services/data_loader.py`, `services/history_service.py`, `components/history_charts.py`,
`pages/1_History_Explorer.py`

---

## 4. Phase 2 — Feature Sensitivity Explorer

### 목적

"공정 값을 바꾸면 실제로 이렇게 된다"가 아니라, **특정 Point의 예측값에 어떤 Feature가
중요하게 작용했고, 그 Feature가 실제 관측 범위 안에서 변화할 때 모델 예측이 얼마나
민감하게 반응하는지**를 보여주는 모델 해석 도구로 설계했다. Recipe 최적화나 인과관계
증명이 아니라는 점을 화면과 문구에 명시했다.

### 설계 결정: SHAP 표시와 Sensitivity 조절 대상의 분리

- **SHAP 기여도 표는 Top-10 전체 Feature**를 그대로 보여준다. 공간 Feature(X, Y,
  radial_position)가 실제로 예측에 중요했다면 그 사실을 숨기지 않기 위함이다.
- **Sensitivity 조절 대상은 공간 Feature를 제외한 Process Feature Top-5**로 제한한다.
  X/Y/radial_position은 "공정 조건"이 아니라 "Wafer 위치 정보"이므로 슬라이더로 조절할
  대상이 아니라고 판단했기 때문이다.
- 한 번에 **1개 Feature만** 선택해 sweep한다. 여러 Feature를 동시에 바꾸면 (1) interaction
  효과로 해석이 어려워지고 (2) 실제 데이터에 없는 비현실적 조합이 만들어지며 (3) 어떤
  Feature 때문에 예측이 변했는지 불분명해지기 때문이다.

### 구현 내용

- Date → Lot → Wafer → Point 순서로 baseline 실제 샘플을 선택. 선택하지 않은 Feature는
  0이나 median으로 대체하지 않고 baseline의 실제 값을 그대로 유지
- Actual Etch Depth(실측) / Model Prediction / Prediction Error를 명확히 구분해 표시
- XGBoost native `pred_contribs`로 local SHAP 계산 (별도 배경 데이터셋 없이 계산되며,
  contribution 합 + bias가 실제 `model.predict()` 값과 정확히 일치함을 검증)
- 선택 Feature의 학습 데이터 분포(min/P05/median/P95/max)를 표시하고, 현재 값이 P05~P95
  범위를 벗어나면 경고
- P05~P95 구간을 25개 grid point로 sweep해 Point Sensitivity Curve(Feature 값 → 예측 Etch
  Depth) 표시, 현재 값은 별도 marker로 강조
- Current/P05/P95 Prediction, 구간 변화량 등 요약 지표 제공
- 보조 기능: "Wafer 전체 영향 보기" — 선택 Feature 값을 동일 Wafer의 89개 Point 전체에
  동일하게 적용해 재예측(X/Y/radial_position은 각 Point 원래 값 유지), Baseline / Simulated /
  Difference Map 3종 비교. 메인 기능이 아닌 버튼 클릭 시에만 노출되는 보조 기능으로 배치
- "SHAP과 sensitivity 분석은 모델의 예측 기여도를 설명하며 물리적 인과관계를 직접
  증명하지 않는다"는 disclaimer를 화면에 고정 노출

### 주요 파일

`services/shap_service.py`, `services/sensitivity_service.py`, `components/sensitivity_charts.py`,
`pages/2_Feature_Sensitivity.py`

---

## 5. Phase 3 — AI Process Analyst

챗봇 UI를 먼저 만들지 않고, **구조화 분석 함수 계층 → RAG → LLM Response Generator →
Chat UI** 순서로 4단계에 걸쳐 구현했다. 원칙은 "LLM이 감으로 원인을 추측하지 않고,
반드시 실제 계산 결과를 먼저 만든 뒤 LLM은 그 결과를 자연어로 설명하는 역할만 한다"이다.

### 5.1 Intent 분류 체계

질문을 아래 6개 Intent로 규칙 기반 분류하고, Intent에 필요한 분석 함수만 선택적으로
호출한다 (값 조회 질문에 SHAP까지 매번 도는 등 불필요한 연산을 피하기 위함).

| Intent | 처리 |
|---|---|
| `VALUE_LOOKUP` | 실측값 조회만 수행 |
| `CHANGE_COMPARE` | 두 시점(직전 관측 가능일 vs 현재) 실측값 비교 |
| `CAUSE_EXPLAIN` | 실측 변화 + Feature 변화량 + SHAP 비교 + 기여 Feature 랭킹 + Sensitivity |
| `SENSITIVITY` | 지정 Feature의 P05~P95 sweep 실행 |
| `KNOWLEDGE_RAG` | 문서 검색 기반 개념 설명 |
| `MIXED` | 구조화 분석과 RAG를 함께 수행 후 결합 |

핵심 라우팅 원칙: **"왜?" 질문이라도 date/point 같은 구체적 분석 대상이 있으면 곧바로
RAG로 보내지 않고 `CAUSE_EXPLAIN`(구조화 분석)으로 먼저 처리한다.** RAG는 분석 대상이
없는 순수 개념/문서 질문에만 사용한다.

"직전 available date"는 달력상 인접일이 아니라 **실제 데이터가 존재하는 날짜 중 가장
최근 날짜**로 정의했다 (예: 7/2, 7/5, 7/17 데이터가 있으면 7/17의 직전은 7/5).

Wafer가 지정되지 않은 질문은 Actual/SHAP 모두 **Lot 내 전체 Wafer의 평균**을 사용하도록
통일했다 (SHAP은 Wafer별로 개별 계산한 뒤 Feature 단위로 평균).

### 5.2 구조화 분석 함수 계층 (`services/analyst/`)

| 파일 | 역할 |
|---|---|
| `entity_parser.py` | 질문에서 date/lot/wafer/point/feature 추출. 실제 존재하는 날짜와만 매칭, Feature는 정확한 이름 우선 → 접두사 부분 매칭까지 단계적으로 처리 |
| `intent_router.py` | 위 6개 Intent 규칙 기반 분류 |
| `history_query.py` | 실측값 조회, 직전 관측 가능일 탐색 |
| `comparison.py` | 실측값 비교, Feature 값 비교, Lot 간 영역(edge/center) 비교 |
| `shap_analysis.py` | Local SHAP 계산/비교, 기여 Feature 랭킹(현재 |SHAP| + Feature 변화량 + SHAP 변화량 3개 기준 결합) |
| `sensitivity_analysis.py` | Feature Sensitivity sweep 실행, 여러 Feature 동시 비교 |
| `point_change_analysis.py` | `analyze_point_change()` — 위 함수들을 순서대로 조합하는 `CAUSE_EXPLAIN`의 본체 |
| `dispatcher.py` | `route_question()` — Intent별로 필요한 함수만 호출해 `AnalysisResult`로 반환 |
| `result_formatter.py` | `AnalysisResult`를 LLM 프롬프트용 텍스트로 변환 (숫자는 그대로 사용, 재계산 없음) |

### 5.3 RAG

- `rag/docs/`에 BOSCH 공정 EDA 및 모델링 방법론 문서(BOSCH Cycle 구조, LOLO 채택 이유,
  Feature Engineering 배경 등) 2건을 Base Knowledge로 배치
- 마크다운을 헤딩(#~###) 단위로 청킹하고, 내용이 거의 없는 목차성 청크(40자 미만)는
  제외 (117개 → 80개 유효 청크)
- `paraphrase-multilingual-MiniLM-L12-v2` 임베딩 모델 + ChromaDB로 의미 기반 검색
- 도메인 약어(LOLO, OES, SHAP, QC)를 풀어써서 질의에 덧붙이는 방식으로 약어-전체명
  불일치 문제를 보완
- 검색 결과 중 관련성이 낮은 항목(distance 임계값 초과)은 자동 제외해, 근거 없는 청크를
  프롬프트에 억지로 포함시키지 않도록 함

### 5.4 LLM Response Generator

- 로컬 Ollama(`qwen2.5:7b`)를 사용해 완전히 로컬 환경에서 동작
- 시스템 프롬프트에 다음을 명시적으로 강제
  - 구조화 분석 결과의 숫자만 사용하고 새로 계산하지 않을 것
  - 참고 문서 원문에 실제로 없는 내용은 사전 지식으로 채우지 말고 "찾지 못했다"고 답할 것
  - Feature를 원인으로 단정하지 말고 "모델 기준 기여도"로 표현할 것
  - Recipe/설정값 추천 요청에는 응하지 말고 이 도구가 민감도 분석 도구임을 안내할 것
  - 한국어만 사용할 것
- 질문에 언급된 Feature명이 검색된 RAG 청크 원문에 실제로 등장하는지 코드로 검증해,
  없으면 LLM이 스스로 설명을 지어내지 못하도록 프롬프트에 명시적 경고를 추가하는
  가드레일을 별도로 구현
- disclaimer 문구는 LLM 출력에 이미 포함되어 있는지 코드로 확인 후, 없으면 강제로 부착해
  누락 없이 항상 포함되도록 함
- 아래 기준으로 응답 품질을 검증
  - 답변이 장황하거나 질문과 무관하지 않은지
  - 숫자를 실제로 새로 만들어내지 않는지
  - `MIXED` 질문에서 구조화 분석 결과와 RAG 내용을 뒤섞지 않고 구분해 답하는지
  - 근거 문서에 없는 개념을 "모른다"고 정직하게 답하는지
  - "장비 recipe 최적값을 알려달라" 같은 이 서비스 범위를 벗어난 질문을 적절히 차단하는지

### 5.5 Chat UI

- 채팅 히스토리형이 아니라, **질문 1건 → 구조화된 결과 화면** 형태로 설계
- 상단에 4개 예시 질문 버튼 배치 — 클릭 시 입력창이 자동으로 채워져 시연 중 오타
  리스크를 줄임
- 기본 화면은 자연어 답변만 깔끔하게 노출
- `KNOWLEDGE_RAG`/`MIXED`일 때만 답변 아래 "근거 문서" 목록(출처 파일명) 표시
- "분석 상세 보기" expander 안에 Intent, Parsed Entities, 구조화 분석 결과 원문, Actual
  Comparison, Top SHAP Features 테이블, Sensitivity Result, RAG Sources(원문 일부 포함)를
  모두 펼쳐볼 수 있게 해, 발표 시 근거를 즉시 제시할 수 있도록 함

### 주요 파일

`services/analyst/*`, `rag/*`, `pages/3_AI_Assistant.py`

---

## 6. 전체 아키텍처

```text
bosch_etch_service_mvp/
│
├── app.py                        # 진입점, 서비스 소개
│
├── pages/
│   ├── 1_History_Explorer.py     # Phase 1
│   ├── 2_Feature_Sensitivity.py  # Phase 2
│   └── 3_AI_Assistant.py         # Phase 3 Chat UI
│
├── services/
│   ├── data_loader.py            # 원본 CSV 로드, Point ID 매핑, 표준 데이터셋 구성
│   ├── history_service.py        # History Explorer 필터/비교 로직
│   ├── model_loader.py           # 모델·feature 아티팩트 로드
│   ├── shap_service.py           # Local SHAP 계산 (XGBoost native pred_contribs)
│   ├── sensitivity_service.py    # Feature sweep, wafer 전체 시뮬레이션
│   └── analyst/                  # AI Assistant 구조화 분석 함수 계층 (Intent Router 포함)
│
├── components/
│   ├── history_charts.py         # Wafer Map(실측), Point Trend 차트
│   └── sensitivity_charts.py     # Sensitivity Curve, Wafer 예측/차이 Map
│
├── rag/
│   ├── docs/                     # Base Knowledge 마크다운 문서
│   ├── ingestion.py               # 문서 청킹
│   ├── retrieval.py               # 임베딩 인덱싱/검색 (ChromaDB)
│   └── assistant.py               # 프롬프트 조립 + Ollama 호출
│
├── scripts/
│   └── export_point_model.py     # 원본 데이터 → 모델/feature_ranges 아티팩트 생성
│
├── artifacts/                    # 학습된 모델, feature 목록/분포, point 좌표 매핑
└── data/                         # 원본 측정/공정 데이터
```

데이터 흐름은 다음과 같다.

```text
data/*.csv, *.xlsx
      ↓  (scripts/export_point_model.py)
artifacts/point_model_xgb.json, feature_columns.json, feature_ranges.json,
point_coordinate_map.csv
      ↓  (services/data_loader.py, model_loader.py)
History Explorer / Feature Sensitivity / AI Assistant (services/analyst/)
      ↓  (필요 시)
rag/ (문서 검색) → Ollama (자연어 생성) → Chat UI
```

---

## 7. 설계 원칙 요약

프로젝트 전반에 걸쳐 일관되게 지킨 원칙은 다음과 같다.

1. **Actual과 Prediction을 UI에서 항상 명확히 구분한다.** History Explorer는 실측값만,
   Feature Sensitivity/AI Assistant는 Prediction임을 항상 표시한다.
2. **날짜/Point 매핑을 하드코딩하지 않는다.** 실제 데이터에서 자동으로 읽어온다.
3. **SHAP과 Sensitivity 결과를 인과관계로 설명하지 않는다.** "모델이 어떻게 반응했는가"를
   보여주는 도구이지, 실제 물리적 원인을 증명하는 도구가 아니라는 점을 매 화면에 명시한다.
4. **Sensitivity 분석은 한 번에 1개 Feature만 변경한다.** Feature 간 interaction으로 인한
   해석 혼란과 비현실적 조합 생성을 방지하기 위함이다.
5. **여러 Wafer/Lot을 비교할 때는 동일한 color scale을 사용한다.** 개별 그래프마다 색상
   범위가 달라지면 비교 자체가 왜곡되기 때문이다.
6. **RAG보다 구조화 분석을 우선한다.** "왜?"라는 질문이 곧바로 문서 검색으로 가지 않고,
   실제 데이터 계산 결과가 먼저 만들어진 뒤에만 LLM이 이를 설명하도록 강제한다.
7. **근거 없는 답변을 만들지 않는다.** 참고 문서에 없는 개념은 모델이 아는 척 설명하지
   않고 "찾지 못했다"고 답하도록 프롬프트와 코드 양쪽에서 강제한다.
8. **각 Phase는 완료 조건을 만족한 뒤에만 다음 단계로 진행한다.** History Explorer 완성 전
   Feature Sensitivity를 만들지 않고, Feature Sensitivity 완성 전 AI Assistant(RAG/LLM/UI)를
   만들지 않았다.
