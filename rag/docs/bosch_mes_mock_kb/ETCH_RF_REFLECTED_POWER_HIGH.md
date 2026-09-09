---
document_id: TS-ETCH-001
title: RF Reflected Power High Troubleshooting Guide
document_type: troubleshooting
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [rf, reflected_power, matching, plasma, bosch]
---

# RF Reflected Power High Troubleshooting Guide

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## 목적
Source RF 또는 Bias/Platen RF의 Reflected Power가 baseline 대비 상승했을 때 확인 순서를 표준화한다.

## 대표 증상
- Reflected Power의 지속적 상승 또는 반복 spike
- 동일 Recipe에서 Lot 간 Etch Depth 편차 증가
- Center/Edge spatial variation 증가
- Plasma ignition 이후 안정화 지연
- Pressure/Gas/Matching 관련 신호의 동시 변화

## 1차 확인
1. Forward Power가 정상인지 확인
2. Reflected Power가 순간 spike인지 지속 변화인지 구분
3. 직전 정상 Lot과 동일 Recipe인지 확인
4. Pressure, Gas Flow, Matching 관련 trend를 같은 시간축에서 비교
5. 최근 PM/Cleaning/Seasoning 이력 확인

## 가능한 원인 후보
### RF Matching 상태 변화
- Matching network position 변화
- tuning capacitor 관련 signal 변화
- ignition/steady-state 구간의 차이

### Chamber Condition 변화
- cleaning 직후 여부
- seasoning/conditioning 여부
- 누적 wafer count
- wall/polymer 상태 변화 가능성

### Pressure Control 변화
- pressure mean/std 변화
- APC/throttle response 변화
- cycle transition 후 settling 지연

### Gas Delivery 변화
- MFC actual/setpoint deviation
- SF6/C4F8 전환 응답 지연
- 공급계통 alarm

## 권장 분석 흐름
```text
Reflected Power 이상
→ 데이터/센서 이상 확인
→ Forward Power 확인
→ 직전 정상 Lot 비교
→ Pressure/Gas/Matching 비교
→ PM/Cleaning/Seasoning 이력 확인
→ Wafer 결과 영향 확인
→ 엔지니어 판단
```

## AI Assistant 질문 예시
- RF reflected power가 높아졌을 때 무엇을 확인해야 해?
- SourceRFReflectedPower 상승 관련 troubleshooting 문서 찾아줘.
- 7월 23일 RF 변화와 pressure 변화가 같이 있었어?

## 해석 주의
Reflected Power 상승 + SHAP 기여도 상승 + 유사 문서 검색이 동시에 나타나도 실제 원인을 자동 확정하지 않는다.
