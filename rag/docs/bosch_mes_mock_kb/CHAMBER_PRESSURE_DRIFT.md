---
document_id: TS-ETCH-002
title: Chamber Pressure Drift Investigation Guide
document_type: troubleshooting
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [pressure, apc, throttle, drift, bosch]
---

# Chamber Pressure Drift Investigation Guide

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## 목적
BOSCH DRIE 중 Chamber Pressure의 평균 이동 또는 cycle-to-cycle 변동 증가가 관찰될 때 점검 순서를 정의한다.

## 대표 증상
- 동일 Recipe에서 pressure baseline 이동
- cycle 간 pressure ripple 증가
- etch/passivation 전환 후 안정화 지연
- wafer order에 따른 pressure drift
- Etch Depth/Uniformity 변화와 동시 발생

## 확인 후보
### APC / Throttle
- valve position trend
- 동일 setpoint 대비 actual response
- overshoot/settling time

### Gas Flow
- MFC actual/setpoint deviation
- SF6/C4F8 switching response
- gas supply event

### Chamber Condition
- cleaning/seasoning 이력
- 누적 wafer count
- lot progression trend

### Vacuum
- base pressure trend
- pump/alarm history
- leak 관련 이상 징후

## 함께 볼 신호
```text
Pressure
Gas Flow
RF Forward/Reflected Power
Valve Position
Cycle Number
Wafer Order
Etch Depth
```

평균뿐 아니라 std, min/max, early/late mean, cycle variation도 비교한다.

## AI Assistant 질문 예시
- 최근 Lot에서 chamber pressure drift가 있었어?
- Pressure_std가 커졌을 때 같이 봐야 할 항목은?
- Etch Depth 변화와 pressure drift가 같은 시점이야?

## 해석 주의
Pressure 변화와 결과 변화의 동시성은 원인 확정이 아니다. RF, gas, chamber condition, recipe 이력을 함께 검토한다.
