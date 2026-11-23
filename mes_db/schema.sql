-- ============================================================================
-- BOSCH Manufacturing AI Assistant V4 Phase 4 - MES-like Mock Data Model
--
-- 중요: 이 스키마와 데이터는 전부 가상(Mock)이다. 실제 BOSCH 사내 MES/ERP 스키마,
-- 실제 설비/Recipe/Lot 이력이 아니다. 공개 BOSCH 식각 데이터셋(history_dataset)과
-- 자연스럽게 "연결 가능한 형태"로만 설계했을 뿐, 이 테이블의 어떤 값도 공개
-- 데이터셋의 실제 측정값과 실제 인과관계를 갖지 않는다. 모든 row는
-- data_provenance='MOCK_GENERATED'로 명시한다 (rag/docs/bosch_mes_mock_kb의
-- Mock Internal Knowledge Base 표기 원칙과 동일한 선을 DB 레벨에서 지킨다).
--
-- 이번 Phase 범위: 스키마/목데이터 설계와 Docker 실행 준비까지만. SQLAlchemy
-- Repository, Agent Tool 연결, LLM이 SQL을 생성하는 기능은 다음 Phase에서 다룬다.
-- ============================================================================

-- 재실행 시 깨끗하게 다시 만들 수 있도록 역순으로 DROP (FK 의존성 역순).
DROP TABLE IF EXISTS yield_history;
DROP TABLE IF EXISTS equipment_event;
DROP TABLE IF EXISTS wafer;
DROP TABLE IF EXISTS lot;
DROP TABLE IF EXISTS recipe;
DROP TABLE IF EXISTS equipment;

-- ----------------------------------------------------------------------------
-- 1. equipment: 식각 설비(Chamber) 정보.
--
-- 존재 이유: MES류 시스템에서 Lot/Wafer가 "어떤 장비에서 처리됐는지"는 항상
-- 1급 정보다. equipment_event(알람)도 결국 특정 장비에 귀속되므로, 장비를
-- 먼저 정규화된 엔티티로 둬야 나머지 테이블이 자연스럽게 참조할 수 있다.
-- rag/docs/bosch_mes_mock_kb 문서들의 equipment_id(예: ETCH-01)와 표기를
-- 맞춰, 향후 RAG 문서와 DB 레코드가 같은 장비를 가리키는 것처럼 보이게
-- 한다(실제 연동은 하지 않음 - 표기만 일관되게 유지).
-- ----------------------------------------------------------------------------
CREATE TABLE equipment (
    equipment_id        VARCHAR(20)  PRIMARY KEY,  -- 예: 'ETCH-01' (사람이 읽는 자연키. MES 현장에서 흔한 방식)
    equipment_name       VARCHAR(100) NOT NULL,
    equipment_type       VARCHAR(50)  NOT NULL,     -- 예: 'ICP_DRIE'
    chamber_count         SMALLINT     NOT NULL DEFAULT 1,
    install_date          DATE,
    status                 VARCHAR(20)  NOT NULL DEFAULT 'ACTIVE',  -- ACTIVE | MAINTENANCE | RETIRED
    data_provenance        VARCHAR(20)  NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at             TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 2. recipe: 식각 공정 Recipe(파라미터 세트) 정보.
--
-- 존재 이유: 동일 장비라도 Recipe가 바뀌면 공정 거동이 달라진다. Lot이 어떤
-- Recipe로 처리됐는지를 알아야 "Recipe 변경이 있었는지"를 MES 관점에서 조회할
-- 수 있다. rag/docs/bosch_mes_mock_kb/BOSCH_RECIPE_CHANGE_GUIDE.md가 이미
-- "Recipe 변경 검토" 문서로 존재하므로, 그 문서가 가리키는 대상을 DB에도
-- 엔티티로 둔다.
-- ----------------------------------------------------------------------------
CREATE TABLE recipe (
    recipe_id              VARCHAR(20)  PRIMARY KEY,  -- 예: 'RCP-BOSCH-STD-01'
    recipe_name             VARCHAR(100) NOT NULL,
    process_type              VARCHAR(50)  NOT NULL DEFAULT 'BOSCH_DRIE',
    target_etch_depth_um      NUMERIC(8,3),            -- Recipe가 목표하는 식각 깊이 (가상 목표값)
    version                   VARCHAR(10)  NOT NULL DEFAULT '1.0',
    effective_from             DATE         NOT NULL,
    data_provenance            VARCHAR(20)  NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at                 TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 3. lot: 생산 Lot(배치) 정보.
--
-- 존재 이유: 공개 BOSCH 데이터셋의 history_dataset이 date 1개당 lot_number
-- 1개로 구성돼 있다(2024_07_02 -> lot 1, ... 2024_08_22 -> lot 10). 이 Mock
-- lot 테이블의 lot_number는 그 공개 데이터셋의 lot_number와 "표기만" 맞춘다
-- (같은 숫자를 쓴다는 것 자체가 실제 설비/공정 연동을 뜻하지 않는다 - 이
-- 숫자 일치는 포트폴리오 설명/시연의 편의를 위한 것이며, Public BOSCH Dataset과
-- Mock MES 사이에 실제 인과관계가 있다고 주장하지 않는다).
--
-- FK: equipment_id -> equipment, recipe_id -> recipe.
-- ----------------------------------------------------------------------------
CREATE TABLE lot (
    lot_id                  SERIAL        PRIMARY KEY,
    lot_number               INTEGER       NOT NULL UNIQUE,  -- 공개 데이터셋 lot_number와 표기만 맞춤 (1~10)
    equipment_id              VARCHAR(20)   NOT NULL REFERENCES equipment(equipment_id),
    recipe_id                 VARCHAR(20)   NOT NULL REFERENCES recipe(recipe_id),
    process_date                DATE          NOT NULL,         -- 공개 데이터셋의 date(YYYY_MM_DD)와 표기만 맞춤
    scenario_tag                VARCHAR(40)   NOT NULL DEFAULT 'NORMAL',
        -- NORMAL | PRESSURE_DRIFT | RF_REFLECTED_POWER_HIGH | HELIUM_BACKSIDE_FAULT
    lot_status                   VARCHAR(20)   NOT NULL DEFAULT 'COMPLETED',
    data_provenance               VARCHAR(20)   NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at                    TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 4. wafer: Lot에 속한 개별 Wafer.
--
-- 존재 이유: 공개 데이터셋도 lot_number + wafer_number로 식별된다. Mock MES도
-- 같은 단위(Lot 안에 Wafer 1~N)로 둬야 "Lot 조회 -> Wafer 목록 -> 그 중 특정
-- Wafer의 공정 맥락"이라는 자연스러운 조회 흐름을 실습할 수 있다.
--
-- FK: lot_id -> lot.
-- ----------------------------------------------------------------------------
CREATE TABLE wafer (
    wafer_id                SERIAL        PRIMARY KEY,
    lot_id                    INTEGER       NOT NULL REFERENCES lot(lot_id),
    wafer_number               SMALLINT      NOT NULL,          -- Lot 내 순번 (1~10, 공개 데이터셋과 표기만 맞춤)
    wafer_slot_status            VARCHAR(20)   NOT NULL DEFAULT 'PROCESSED',
    data_provenance               VARCHAR(20)   NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at                    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    UNIQUE (lot_id, wafer_number)
);

-- ----------------------------------------------------------------------------
-- 5. equipment_event: 설비 알람/이벤트 로그.
--
-- 존재 이유: rag/docs/bosch_mes_mock_kb의 Troubleshooting 문서(Pressure Drift,
-- RF Reflected Power High, Helium Backside Fault)가 묘사하는 "증상"을 구조화된
-- 이벤트로도 가질 수 있어야, 향후(Phase 5/6) "이 Lot 처리 중 어떤 알람이
-- 있었는가"를 MES 쿼리로 보여줄 수 있다. 이벤트는 특정 Lot(공정 구간) 또는
-- 특정 장비에 귀속된다.
--
-- FK: equipment_id -> equipment, lot_id -> lot (NULL 허용: 특정 Lot과 무관한
-- 장비 레벨 이벤트도 있을 수 있음).
-- ----------------------------------------------------------------------------
CREATE TABLE equipment_event (
    event_id                 SERIAL        PRIMARY KEY,
    equipment_id               VARCHAR(20)   NOT NULL REFERENCES equipment(equipment_id),
    lot_id                       INTEGER       REFERENCES lot(lot_id),
    event_type                    VARCHAR(50)   NOT NULL,
        -- 예: PRESSURE_DRIFT_ALARM | RF_REFLECTED_POWER_HIGH_ALARM | HELIUM_BACKSIDE_FAULT_ALARM | ROUTINE_PM
    severity                      VARCHAR(20)   NOT NULL DEFAULT 'WARNING',  -- INFO | WARNING | CRITICAL
    event_timestamp                 TIMESTAMPTZ   NOT NULL,
    description                      TEXT,
    data_provenance                   VARCHAR(20)   NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at                        TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 6. yield_history: Lot 단위 수율(Yield) 이력.
--
-- 존재 이유: 공개 데이터셋에는 "Si Etch Depth 실측값"만 있고 "그 Lot의 최종
-- 수율"은 없다. MES에는 보통 수율 집계가 별도로 존재하므로, 이를 Mock으로
-- 추가해 "이 Lot의 수율이 scenario_tag와 대략 맞는 방향으로 움직이는" 가상
-- 시나리오를 만든다(공개 데이터셋 실측값과 연동해 계산한 값이 아니라, Lot의
-- scenario_tag에 맞춰 손으로 채운 Mock 값이다 - 실제 인과관계를 주장하지 않음).
--
-- FK: lot_id -> lot.
-- ----------------------------------------------------------------------------
CREATE TABLE yield_history (
    yield_id                  SERIAL        PRIMARY KEY,
    lot_id                      INTEGER       NOT NULL UNIQUE REFERENCES lot(lot_id),
    total_wafers                  SMALLINT      NOT NULL,
    good_wafers                    SMALLINT      NOT NULL,
    yield_rate_percent                NUMERIC(5,2)  NOT NULL,
    data_provenance                    VARCHAR(20)   NOT NULL DEFAULT 'MOCK_GENERATED',
    created_at                         TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 조회 편의를 위한 최소 인덱스 (이 Phase에서 쓸 실습 쿼리 기준).
-- ----------------------------------------------------------------------------
CREATE INDEX idx_lot_process_date ON lot(process_date);
CREATE INDEX idx_lot_scenario_tag ON lot(scenario_tag);
CREATE INDEX idx_wafer_lot_id ON wafer(lot_id);
CREATE INDEX idx_equipment_event_lot_id ON equipment_event(lot_id);
CREATE INDEX idx_equipment_event_type ON equipment_event(event_type);
