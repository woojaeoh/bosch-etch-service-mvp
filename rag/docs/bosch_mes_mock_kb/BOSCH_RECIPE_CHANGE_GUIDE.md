---
document_id: WI-ETCH-001
title: BOSCH Recipe Change Review Guide
document_type: process_standard
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [recipe, change_control, bosch, process]
---

# BOSCH Recipe Change Review Guide

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## 목적
Recipe 변경 전후 비교와 검증 항목을 정의한다. AI가 최적 Recipe를 자동 추천하거나 설비에 write하는 용도가 아니다.

## 대표 관리 범주
- Etch step gas condition
- Passivation step gas condition
- Source RF Power
- Bias/Platen RF Power
- Chamber Pressure
- Step Duration
- Number of Cycles
- Temperature-related condition
- Backside cooling condition

## 변경 전
- 변경 목적 정의
- 평가 지표 정의: Etch Depth, Uniformity, Profile 등
- baseline Lot 확보
- 동일 장비/유사 chamber condition 확보
- 최근 PM/Cleaning 여부 확인

## 변경 후 비교
```text
Baseline Lot
vs
Changed Recipe Lot
```

확인:
- wafer 평균 Etch Depth
- 89-point spatial distribution
- center/middle/edge
- wafer-to-wafer variation
- lot progression
- process signal
- alarm/event

## 해석 원칙
Recipe 변경 효과와 chamber condition, wafer order, equipment drift, measurement variation을 분리해서 본다.
단일 Lot만으로 효과를 확정하지 않는다.

## AI Assistant가 할 수 있는 것
- Recipe 이력 조회
- 변경 전후 비교
- 관련 process feature 요약
- troubleshooting 문서 검색

## AI Assistant가 하면 안 되는 것
- 최적 Recipe 값 자동 확정
- 검증 없는 parameter 변경 권고
- 설비에 Recipe 자동 write
