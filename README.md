# BOSCH Etch Intelligence — Manufacturing AI 분석 서비스

과거 Wafer의 실제 89-point Etch Depth 분포를 탐색하고, 변화가 발생한 위치의 모델 기여 Feature를
분석하며, 관심 Process Feature를 조절했을 때 Etch Depth가 어떻게 달라지는지 확인할 수 있는
Streamlit 서비스입니다.

## 현재 구현

- **History Explorer**: 실제 10개 Day/Lot의 89-point Si Etch Depth(실측값) 탐색, 최대 4개 Lot 비교, Point별 날짜 추세
- **Feature Sensitivity**: 특정 Point의 local SHAP Top-10 기여 Feature 확인, Process Feature 1개를 실제 관측 범위(P05~P95) 내에서 sweep한 sensitivity 분석, 필요 시 89-point Wafer 전체 영향 보기
- **AI Assistant**: 위 실측/SHAP/Sensitivity 분석 결과를 구조화 함수로 먼저 계산한 뒤, 필요할 때만 RAG 문서를 참고해 Ollama로 자연어 답변 생성

## 1. 설치

```bash
pip install -r requirements.txt
```

## 2. 서비스용 모델 export

History Explorer / Feature Sensitivity / AI Assistant는 `artifacts/`의 모델·feature 아티팩트를 사용합니다.

```bash
python scripts/export_point_model.py \
  --wafer-features ~/BOSCH_DATASET/outputs/06_feature_engineering/wafer_feature_table.csv \
  --point-target ~/BOSCH_DATASET/Si_Oxide_etch_89_points.csv
```

성공하면:

```text
artifacts/
├── point_model_xgb.json
├── feature_columns.json
├── feature_ranges.json
├── point_coordinate_map.csv
├── model_meta.json
└── deployment_training_meta.json
```

이 생성됩니다.

## 3. AI Assistant를 쓰려면 (선택)

```bash
brew install ollama
ollama serve
ollama pull qwen2.5:7b
```

`rag/docs/`에 있는 마크다운 문서가 최초 질문 시 자동으로 임베딩되어 `rag/chroma_store/`에 인덱싱됩니다.

## 4. Streamlit 실행

```bash
streamlit run app.py
```

## 모델 기준

Point-level 서비스 모델:

- Model: XGBoost
- Feature: SHAP Top-20 (Wafer-level Process Feature + X/Y/radial_position)
- Validation: Leave-One-Lot-Out
- Lot-macro Point MAE: 0.1483
- Lot-macro Wafer MAE: 0.1179

전체 77개 Feature baseline:

- Lot-macro Point MAE: 0.1675
- Lot-macro Wafer MAE: 0.1355

## 코드 구조

```text
app.py
pages/
├── 1_History_Explorer.py
├── 2_Feature_Sensitivity.py
└── 3_AI_Assistant.py
services/
├── data_loader.py
├── history_service.py
├── model_loader.py
├── shap_service.py
├── sensitivity_service.py
└── analyst/          # AI Assistant의 구조화 분석 함수 계층
components/
├── history_charts.py
└── sensitivity_charts.py
rag/                   # RAG (문서 인덱싱/검색) + Ollama 연동
```

## 안내 원칙

- History Explorer는 실제 측정 `si_etch`만 보여주며 모델 예측이 아닙니다.
- Feature Sensitivity와 AI Assistant는 모델 민감도 분석 도구이며, Recipe 추천이나 인과관계 증명이 아닙니다.
