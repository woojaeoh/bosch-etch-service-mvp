# BOSCH MES Mock Internal Knowledge Base

RAG/Manufacturing AI Assistant 고도화를 위한 가상 사내 지식 문서 세트입니다.

## 파일과 유형

| 파일 | document_type | 역할 |
|---|---|---|
| ETCH_RF_REFLECTED_POWER_HIGH.md | troubleshooting | RF Reflected Power 이상 |
| CHAMBER_PRESSURE_DRIFT.md | troubleshooting | Pressure Drift |
| HELIUM_BACKSIDE_PRESSURE_FAULT.md | troubleshooting | Backside He/Thermal |
| BOSCH_RECIPE_CHANGE_GUIDE.md | process_standard | Recipe 변경 검토 |
| ETCH_NON_UNIFORMITY_CASE_01.md | defect_report | Spatial Non-uniformity Case |
| EQUIPMENT_ALARM_RESPONSE_GUIDE.md | equipment_manual | MES Alarm 대응 |

## Day 4 구현 권장

1. YAML front matter를 metadata로 파싱
2. Markdown heading 단위 chunking
3. Chroma metadata에 다음 저장
   - document_id
   - title
   - document_type
   - process_type
   - equipment_type
   - equipment_id
   - version
   - created_at
   - security_level
   - tags
   - source_path
4. `search_troubleshooting_cases`
   - 우선 `document_type=troubleshooting`
5. `search_technical_documents`
   - `process_standard`, `equipment_manual`, `defect_report` 등 허용
6. 검색 결과에는 source/title/document_type을 노출
7. retrieved chunk에 없는 내용을 근거처럼 만들지 않음

## 포트폴리오 표기
'실제 기업 사내 문서'가 아니라 '가상의 MES/제조 사내 지식베이스를 설계하여 RAG에 적용'했다고 표현합니다.
