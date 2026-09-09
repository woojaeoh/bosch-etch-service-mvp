---
document_id: TS-ETCH-003
title: Backside Helium Pressure Fault Guide
document_type: troubleshooting
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [helium, backside_cooling, thermal, wafer, chuck]
---

# Backside Helium Pressure Fault Guide

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## 목적
Wafer backside cooling과 관련된 Helium pressure 이상이 관찰될 때 thermal condition 변화 가능성을 확인한다.

## 대표 증상
- He pressure setpoint 대비 actual deviation
- pressure fluctuation 증가
- Heater/Chuck temperature 관련 signal 변화
- Etch Depth repeatability 저하
- Center/Edge 결과 차이 변화
- chuck/clamp 관련 alarm 동반 가능

## 점검 후보
### Wafer/Chuck 상태
- wafer clamping 상태
- backside contact
- chuck/ESC 관련 alarm
- wafer handling event

### Helium Supply/Control
- setpoint vs actual
- stabilization time
- valve/control response
- supply alarm

### Thermal Trend
- heater/chuck temperature trend
- wafer order에 따른 thermal drift
- early/late process feature 차이

## 분석 원칙
Backside He는 thermal management와 연결되는 설비 신호이므로 결과 변화와 함께 확인할 가치가 있다.
하지만 `He pressure 감소 → wafer 온도 상승 → etch 증가`와 같은 단순 인과 사슬은 자동 확정하지 않는다.

## AI Assistant 질문 예시
- Backside helium pressure가 불안정하면 무엇을 확인해야 해?
- He pressure 변화와 wafer edge 결과를 같이 비교해줘.
- Heater 관련 feature와 helium fault가 같이 변했어?
