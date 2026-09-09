---
document_id: CR-ETCH-001
title: Etch Non-Uniformity Investigation Case 01
document_type: defect_report
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [non_uniformity, spatial, edge, etch_depth, defect]
---

# Etch Non-Uniformity Investigation Case 01

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## Case Summary
가상 생산 Lot에서 89-point Etch Depth map을 비교했을 때, 직전 정상 Lot 대비 edge 영역의 변화폭이 center보다 크게 나타난 상황을 가정한다.

## 분석 목적
```text
Actual Wafer Map
+ Process Feature Change
+ SHAP
+ Sensitivity
+ Equipment History
+ Troubleshooting Knowledge
```

## 분석 절차
### 1. 실제 측정
- 전체 89-point map 확인
- 동일 color scale 유지
- center/middle/edge 비교
- wafer 간 repeatability 확인

### 2. Process Feature 비교
직전 정상 Lot 대비 RF, Pressure, Temperature, Gas, Wafer Order 관련 feature를 비교한다.

### 3. SHAP
질문:
> 모델이 해당 Point의 예측값을 만들 때 어떤 Feature를 크게 사용했는가?

SHAP은 실제 원인 증명이 아니다.

### 4. Sensitivity
선택 Feature를 관측 범위 내에서 변화시켜 prediction 반응을 확인한다.
이는 model what-if이며 recipe optimization이 아니다.

### 5. Equipment / Knowledge
- 동시간대 alarm
- PM/Cleaning
- chamber conditioning
- 유사 troubleshooting 사례

## 확인 후보
- gas/plasma distribution 변화 가능성
- thermal condition
- chamber condition
- pressure/RF stability
- wafer clamping/handling
- measurement variation

## AI 답변 권장 구조
```text
[현상]
[실제 데이터]
[모델 기여]
[설비 이력]
[관련 문서]
[확인 우선순위]
[엔지니어 검증 필요]
```
