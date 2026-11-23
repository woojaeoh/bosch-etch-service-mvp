-- ============================================================================
-- BOSCH Manufacturing AI Assistant V4 Phase 4 - MES-like Mock Seed Data
--
-- 모든 row는 data_provenance='MOCK_GENERATED'다. 공개 BOSCH 식각 데이터셋의
-- date/lot_number/wafer_number와 "표기"만 맞춰 구성했을 뿐(2024_07_02~
-- 2024_08_22 10개 날짜 = lot_number 1~10, 각 Lot당 wafer 1~10), 실제 그
-- 데이터셋의 측정값과는 아무 연동도 하지 않는다. 시나리오(PRESSURE_DRIFT 등)는
-- rag/docs/bosch_mes_mock_kb 문서가 묘사하는 증상을 구조화된 이벤트/수율로
-- "그럴듯하게 표현"한 것일 뿐, 실제 Si Etch Depth 변화를 이 이벤트가
-- 유발했다고 주장하지 않는다.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. equipment (2대: 메인 Etch 장비 1대 + 보조 1대. rag 문서의 equipment_id
--    표기(ETCH-01)와 일치시킨다.)
-- ----------------------------------------------------------------------------
INSERT INTO equipment (equipment_id, equipment_name, equipment_type, chamber_count, install_date, status, data_provenance) VALUES
('ETCH-01', 'BOSCH DRIE Etcher #1', 'ICP_DRIE', 1, '2022-03-01', 'ACTIVE', 'MOCK_GENERATED'),
('ETCH-02', 'BOSCH DRIE Etcher #2', 'ICP_DRIE', 1, '2022-09-15', 'ACTIVE', 'MOCK_GENERATED');

-- ----------------------------------------------------------------------------
-- 2. recipe (표준 Recipe 1개 + 변경 Recipe 1개. BOSCH_RECIPE_CHANGE_GUIDE.md가
--    가리키는 "Recipe 변경" 시나리오를 DB에도 반영한다.)
-- ----------------------------------------------------------------------------
INSERT INTO recipe (recipe_id, recipe_name, process_type, target_etch_depth_um, version, effective_from, data_provenance) VALUES
('RCP-BOSCH-STD-01', 'Standard BOSCH DRIE Cycle Recipe', 'BOSCH_DRIE', 50.000, '1.0', '2023-01-01', 'MOCK_GENERATED'),
('RCP-BOSCH-STD-02', 'Standard BOSCH DRIE Cycle Recipe (Rev.2 - Platen RF 조정)', 'BOSCH_DRIE', 50.000, '2.0', '2024-08-01', 'MOCK_GENERATED');

-- ----------------------------------------------------------------------------
-- 3. lot (공개 데이터셋 10개 날짜 = lot_number 1~10. scenario_tag로 Mock
--    시나리오를 부여한다. 8/1 이후부터는 RCP-02(Recipe 변경 이후)로 둔다.)
-- ----------------------------------------------------------------------------
INSERT INTO lot (lot_number, equipment_id, recipe_id, process_date, scenario_tag, lot_status, data_provenance) VALUES
(1,  'ETCH-01', 'RCP-BOSCH-STD-01', '2024-07-02', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED'),
(2,  'ETCH-01', 'RCP-BOSCH-STD-01', '2024-07-05', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED'),
(3,  'ETCH-01', 'RCP-BOSCH-STD-01', '2024-07-09', 'RF_REFLECTED_POWER_HIGH',   'COMPLETED', 'MOCK_GENERATED'),
(4,  'ETCH-01', 'RCP-BOSCH-STD-01', '2024-07-11', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED'),
(5,  'ETCH-02', 'RCP-BOSCH-STD-01', '2024-07-19', 'PRESSURE_DRIFT',            'COMPLETED', 'MOCK_GENERATED'),
(6,  'ETCH-01', 'RCP-BOSCH-STD-02', '2024-08-01', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED'),
(7,  'ETCH-01', 'RCP-BOSCH-STD-02', '2024-08-05', 'HELIUM_BACKSIDE_FAULT',     'COMPLETED', 'MOCK_GENERATED'),
(8,  'ETCH-02', 'RCP-BOSCH-STD-02', '2024-08-07', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED'),
(9,  'ETCH-01', 'RCP-BOSCH-STD-02', '2024-08-21', 'PRESSURE_DRIFT',            'COMPLETED', 'MOCK_GENERATED'),
(10, 'ETCH-01', 'RCP-BOSCH-STD-02', '2024-08-22', 'NORMAL',                    'COMPLETED', 'MOCK_GENERATED');

-- ----------------------------------------------------------------------------
-- 4. wafer (Lot 1~10 각각 Wafer 1~10. 공개 데이터셋의 wafer_number 1~10과
--    표기만 맞춘다.)
-- ----------------------------------------------------------------------------
INSERT INTO wafer (lot_id, wafer_number, wafer_slot_status, data_provenance)
SELECT l.lot_id, w.wafer_number, 'PROCESSED', 'MOCK_GENERATED'
FROM lot l
CROSS JOIN (SELECT generate_series(1, 10) AS wafer_number) w;

-- ----------------------------------------------------------------------------
-- 5. equipment_event (각 비-NORMAL Lot에 해당 시나리오 알람을 1~2건씩 부여.
--    rag/docs/bosch_mes_mock_kb의 Troubleshooting 문서 증상 묘사를 구조화된
--    이벤트로 표현한 것일 뿐, 공개 데이터셋 실측값의 실제 원인이라고
--    주장하지 않는다.)
-- ----------------------------------------------------------------------------
INSERT INTO equipment_event (equipment_id, lot_id, event_type, severity, event_timestamp, description, data_provenance) VALUES
-- Lot 3 (2024-07-09, RF_REFLECTED_POWER_HIGH)
('ETCH-01', 3, 'RF_REFLECTED_POWER_HIGH_ALARM', 'WARNING', '2024-07-09 09:15:00+09', 'Platen RF reflected power가 설정 임계값을 초과해 경고 발생 (Mock 이벤트).', 'MOCK_GENERATED'),
('ETCH-01', 3, 'RF_REFLECTED_POWER_HIGH_ALARM', 'WARNING', '2024-07-09 10:42:00+09', '동일 Lot 처리 중 2차 경고 발생, 매칭 네트워크 점검 권고 (Mock 이벤트).', 'MOCK_GENERATED'),

-- Lot 5 (2024-07-19, PRESSURE_DRIFT)
('ETCH-02', 5, 'PRESSURE_DRIFT_ALARM', 'WARNING', '2024-07-19 08:30:00+09', 'Chamber pressure baseline이 이전 Lot 대비 이동, APC valve position trend 점검 권고 (Mock 이벤트).', 'MOCK_GENERATED'),

-- Lot 7 (2024-08-05, HELIUM_BACKSIDE_FAULT)
('ETCH-01', 7, 'HELIUM_BACKSIDE_FAULT_ALARM', 'CRITICAL', '2024-08-05 11:05:00+09', 'Helium backside pressure fault 감지, wafer clamping 상태 확인 필요 (Mock 이벤트).', 'MOCK_GENERATED'),

-- Lot 9 (2024-08-21, PRESSURE_DRIFT)
('ETCH-01', 9, 'PRESSURE_DRIFT_ALARM', 'WARNING', '2024-08-21 14:20:00+09', 'Cycle-to-cycle pressure ripple 증가 감지 (Mock 이벤트).', 'MOCK_GENERATED'),

-- 장비 레벨 이벤트(특정 Lot과 무관, lot_id NULL)
('ETCH-02', NULL, 'ROUTINE_PM', 'INFO', '2024-07-15 06:00:00+09', '정기 예방 점검(Preventive Maintenance) 수행 (Mock 이벤트).', 'MOCK_GENERATED');

-- ----------------------------------------------------------------------------
-- 6. yield_history (NORMAL Lot은 수율 높게, 비정상 시나리오 Lot은 낮게 -
--    scenario_tag에 맞춰 사람이 직접 채운 Mock 값. 공개 데이터셋 실측값으로
--    계산한 값이 아니다.)
-- ----------------------------------------------------------------------------
INSERT INTO yield_history (lot_id, total_wafers, good_wafers, yield_rate_percent, data_provenance) VALUES
(1,  10, 10, 100.00, 'MOCK_GENERATED'),  -- NORMAL
(2,  10, 10, 100.00, 'MOCK_GENERATED'),  -- NORMAL
(3,  10, 7,   70.00, 'MOCK_GENERATED'),  -- RF_REFLECTED_POWER_HIGH
(4,  10, 10, 100.00, 'MOCK_GENERATED'),  -- NORMAL
(5,  10, 6,   60.00, 'MOCK_GENERATED'),  -- PRESSURE_DRIFT
(6,  10, 10, 100.00, 'MOCK_GENERATED'),  -- NORMAL
(7,  10, 5,   50.00, 'MOCK_GENERATED'),  -- HELIUM_BACKSIDE_FAULT
(8,  10, 10, 100.00, 'MOCK_GENERATED'),  -- NORMAL
(9,  10, 8,   80.00, 'MOCK_GENERATED'),  -- PRESSURE_DRIFT
(10, 10, 10, 100.00, 'MOCK_GENERATED'); -- NORMAL
