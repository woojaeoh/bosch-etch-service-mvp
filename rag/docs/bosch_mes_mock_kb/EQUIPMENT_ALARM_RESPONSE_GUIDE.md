---
document_id: WI-EQP-001
title: Etch Equipment Alarm Response Guide
document_type: equipment_manual
process_type: BOSCH_DRIE
equipment_type: ICP_DRIE
equipment_id: ETCH-01
version: "1.0"
created_at: "2026-09-09"
security_level: INTERNAL_MOCK
tags: [alarm, equipment, mes, response, troubleshooting]
---

# Etch Equipment Alarm Response Guide

> **Mock Internal Knowledge Base**
> 이 문서는 공개 데이터 기반 프로젝트를 위해 만든 가상의 사내 문서입니다.
> 실제 기업의 내부 문서, 실제 설비 매뉴얼, 실제 Recipe/장애 이력이 아닙니다.
> 아래 원인과 조치는 점검 후보이며 실제 인과관계를 확정하지 않습니다.


## 목적
MES/설비 로그에서 Alarm이 확인됐을 때 생산 이력, 공정 신호, wafer 결과, 과거 사례를 연결하는 기본 흐름을 정의한다.

## 기본 대응
```text
Alarm 발생
→ alarm code/time 확인
→ 대상 Lot/Wafer trace 연결
→ 공정 중 overlap 여부 확인
→ 동시간대 process signal 확인
→ wafer 결과 영향 확인
→ 과거 동일/유사 사례 검색
→ 엔지니어 판단/조치 기록
```

## 권장 이벤트 필드
```text
event_id
equipment_id
event_time
alarm_code
severity
description
lot_id
wafer_id
acknowledged_by
action_summary
```

## 영향 분석 원칙
Alarm 존재만으로 품질 이상 원인을 확정하지 않는다.

함께 확인:
- alarm time과 processing interval overlap
- 지속시간
- 실제 process signal 변화
- 정상 Lot에서도 같은 alarm이 있었는지
- Recipe 변경 여부
- maintenance history

## Severity 예시
- INFO: 참고
- WARNING: 추가 확인 필요
- CRITICAL: 엔지니어 판단 필요

본 severity는 프로젝트용 mock 분류다.

## AI Assistant 질문 예시
- 7월 23일 Lot 처리 중 발생한 Alarm 보여줘.
- Point 3 이상 시점에 장비 이벤트가 겹쳤어?
- RF Alarm과 관련된 troubleshooting 문서 찾아줘.
- 동일 alarm code가 최근 몇 번 발생했어?

## Human-in-the-loop
AI는 조회/연결/검색/요약까지만 수행한다.
설비 정지/재가동, 원인 확정, Recipe 변경은 엔지니어 권한으로 남긴다.
