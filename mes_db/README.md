# V4 Phase 4 — PostgreSQL MES-like Mock Data Model

이 디렉토리는 **설계와 실습 준비물**만 담는다. 이번 Phase에서 production 코드
(Python/Agent/Tool)는 전혀 수정하지 않는다. PostgreSQL 설치/실행/확인은
사용자가 아래 절차를 따라 **직접** 수행한다.

## 1. ERD (텍스트 다이어그램)

```
equipment (1) ──────────┐
   │                     │
   │ equipment_id        │ equipment_id
   ▼                     ▼
  lot ◄────── recipe   equipment_event
   │ recipe_id              (lot_id nullable)
   │
   ├──(1:N)──► wafer
   │
   └──(1:1)──► yield_history
```

- `equipment` 1 : N `lot` (한 장비가 여러 Lot을 처리)
- `recipe` 1 : N `lot` (한 Recipe가 여러 Lot에 쓰임)
- `lot` 1 : N `wafer` (한 Lot에 Wafer 여러 장)
- `lot` 1 : N `equipment_event` (한 Lot 처리 중 알람 여러 건 가능, Lot 무관 장비 이벤트는 `lot_id` NULL)
- `lot` 1 : 1 `yield_history` (Lot당 수율 집계 1건)
- `equipment` 1 : N `equipment_event` (이벤트는 항상 특정 장비에 귀속)

## 2. 테이블 설계 상세

### 2-1. `equipment`
- **존재 이유**: Lot/이벤트가 모두 "어떤 장비"에 귀속되는지가 MES의 1급 정보. `rag/docs/bosch_mes_mock_kb` 문서의 `equipment_id`(예: `ETCH-01`) 표기와 일치시켜 향후 RAG 문서와 DB가 같은 장비를 가리키는 것처럼 보이게 한다(실제 연동은 Phase 5+에서).
- **PK**: `equipment_id` (자연키, 예: `ETCH-01`)
- **FK**: 없음 (최상위 엔티티)
- **주요 컬럼**: `equipment_type`(ICP_DRIE), `status`(ACTIVE/MAINTENANCE/RETIRED), `data_provenance`
- **관계**: `lot`, `equipment_event`가 참조

### 2-2. `recipe`
- **존재 이유**: 동일 장비라도 Recipe가 바뀌면 거동이 달라진다. `BOSCH_RECIPE_CHANGE_GUIDE.md`가 이미 "Recipe 변경 검토" 문서로 존재하므로 그 대상을 DB 엔티티로도 둔다.
- **PK**: `recipe_id` (예: `RCP-BOSCH-STD-01`)
- **FK**: 없음
- **주요 컬럼**: `target_etch_depth_um`(가상 목표값), `version`, `effective_from`
- **관계**: `lot`이 참조

### 2-3. `lot`
- **존재 이유**: 공개 BOSCH 데이터셋이 date 1개 = lot_number 1개 구조(`2024_07_02`→lot 1, ... `2024_08_22`→lot 10)이므로, 이 Mock lot도 같은 번호 체계로 맞춰 "표기 일치"를 유지한다. 숫자가 같다는 것이 실제 연동을 뜻하지 않음을 명시한다.
- **PK**: `lot_id` (SERIAL, 내부 식별자) — `lot_number`는 별도 UNIQUE 컬럼(공개 데이터셋과 맞추는 자연키)
- **FK**: `equipment_id → equipment`, `recipe_id → recipe`
- **주요 컬럼**: `process_date`, `scenario_tag`(NORMAL/PRESSURE_DRIFT/RF_REFLECTED_POWER_HIGH/HELIUM_BACKSIDE_FAULT), `lot_status`
- **관계**: `wafer`, `equipment_event`, `yield_history`가 참조

### 2-4. `wafer`
- **존재 이유**: 공개 데이터셋도 lot_number+wafer_number로 식별되므로, Mock MES도 같은 단위(Lot 안에 Wafer 1~N)로 둬야 "Lot 조회 → Wafer 목록" 흐름을 실습할 수 있다.
- **PK**: `wafer_id` (SERIAL)
- **FK**: `lot_id → lot`
- **주요 컬럼**: `wafer_number`(Lot 내 순번), `wafer_slot_status`
- **관계**: 다른 테이블이 참조하지 않는 leaf 테이블

### 2-5. `equipment_event`
- **존재 이유**: `rag/docs/bosch_mes_mock_kb`의 Troubleshooting 문서(Pressure Drift / RF Reflected Power High / Helium Backside Fault)가 묘사하는 증상을 구조화된 이벤트로도 가져, 향후 "이 Lot 처리 중 어떤 알람이 있었는가"를 쿼리로 보여줄 수 있게 한다.
- **PK**: `event_id` (SERIAL)
- **FK**: `equipment_id → equipment` (NOT NULL), `lot_id → lot` (NULL 허용 — Lot과 무관한 장비 레벨 이벤트도 있음)
- **주요 컬럼**: `event_type`, `severity`(INFO/WARNING/CRITICAL), `event_timestamp`, `description`
- **관계**: leaf 테이블

### 2-6. `yield_history`
- **존재 이유**: 공개 데이터셋에는 Si Etch Depth 실측값만 있고 "그 Lot의 최종 수율"이 없다. MES에는 보통 수율 집계가 별도 존재하므로 Mock으로 추가해, scenario_tag와 대략 맞는 방향으로 움직이는 가상 시나리오를 만든다.
- **PK**: `yield_id` (SERIAL)
- **FK**: `lot_id → lot` (UNIQUE — Lot당 1건)
- **주요 컬럼**: `total_wafers`, `good_wafers`, `yield_rate_percent`
- **관계**: leaf 테이블

## 3. provenance 원칙

모든 테이블의 모든 row는 `data_provenance = 'MOCK_GENERATED'`를 갖는다. 이 값이 없는 row는 존재하지 않는다 — 스키마 레벨에서 `NOT NULL DEFAULT 'MOCK_GENERATED'`로 강제했다.

## 4. Docker 실행 방법

**`docker run` 단일 명령을 제안한다** (이 프로젝트 규모에서는 `docker compose`보다 단순하고, "컨테이너 하나 띄우고 psql 접속해 확인"이라는 학습 목적에 더 직접적이다. 여러 서비스를 함께 띄울 필요가 생기면 — 예: 나중에 FastAPI까지 — 그때 compose로 전환해도 된다).

```bash
docker run -d \
  --name bosch-mes-postgres \
  -e POSTGRES_USER=bosch_mes \
  -e POSTGRES_PASSWORD=bosch_mes_dev_pw \
  -e POSTGRES_DB=bosch_mes \
  -p 5432:5432 \
  -v "$(pwd)/mes_db:/mes_db" \
  postgres:16
```

- `-v "$(pwd)/mes_db:/mes_db"`: 이 디렉토리(schema.sql/seed.sql)를 컨테이너 안에서 `/mes_db` 경로로 그대로 읽을 수 있게 마운트한다. 프로젝트 루트에서 실행해야 경로가 맞는다.
- 포트 5432가 로컬에서 이미 쓰이고 있다면 `-p 5433:5432`처럼 바꾸고, 이후 접속 명령의 포트도 맞춰준다.

## 5. 직접 실습할 절차

### 5-1. 컨테이너 실행 확인
```bash
docker ps --filter name=bosch-mes-postgres
docker logs bosch-mes-postgres   # "database system is ready to accept connections" 확인
```

### 5-2. `psql` 접속
```bash
docker exec -it bosch-mes-postgres psql -U bosch_mes -d bosch_mes
```

### 5-3. 스키마/시드 적용 (컨테이너 안에서, 위 접속과 별도 터미널 또는 psql 밖에서)
```bash
docker exec -i bosch-mes-postgres psql -U bosch_mes -d bosch_mes < mes_db/schema.sql
docker exec -i bosch-mes-postgres psql -U bosch_mes -d bosch_mes < mes_db/seed.sql
```
(또는 마운트해 둔 `/mes_db` 경로를 그대로 써도 된다: `docker exec -it bosch-mes-postgres psql -U bosch_mes -d bosch_mes -f /mes_db/schema.sql`)

### 5-4. 테이블 목록 확인 (`psql` 안에서)
```sql
\dt
```
6개 테이블(`equipment`, `recipe`, `lot`, `wafer`, `equipment_event`, `yield_history`)이 보여야 한다.

### 5-5. 테이블 구조 확인
```sql
\d equipment
\d lot
\d equipment_event
```

### 5-6. 기본 조회
```sql
SELECT * FROM equipment;
SELECT * FROM lot ORDER BY lot_number;
SELECT * FROM equipment_event ORDER BY event_timestamp;
```

### 5-7. FK 관계가 실제로 연결되는 JOIN 예제

**예제 1 — Lot별로 장비/Recipe/수율을 한 번에 조회 (equipment, recipe, lot, yield_history 4-way JOIN)**
```sql
SELECT
    l.lot_number,
    l.process_date,
    l.scenario_tag,
    e.equipment_name,
    r.recipe_name,
    y.yield_rate_percent
FROM lot l
JOIN equipment e ON e.equipment_id = l.equipment_id
JOIN recipe r ON r.recipe_id = l.recipe_id
JOIN yield_history y ON y.lot_id = l.lot_id
ORDER BY l.lot_number;
```

**예제 2 — 비정상 시나리오 Lot에 대해 설비 알람 이벤트를 함께 조회 (lot, equipment_event JOIN + scenario_tag 필터)**
```sql
SELECT
    l.lot_number,
    l.process_date,
    l.scenario_tag,
    ev.event_type,
    ev.severity,
    ev.event_timestamp,
    ev.description
FROM lot l
JOIN equipment_event ev ON ev.lot_id = l.lot_id
WHERE l.scenario_tag != 'NORMAL'
ORDER BY l.lot_number, ev.event_timestamp;
```

**예제 3 (선택) — 특정 Lot의 Wafer 10장이 모두 존재하는지 확인**
```sql
SELECT l.lot_number, w.wafer_number, w.wafer_slot_status
FROM lot l
JOIN wafer w ON w.lot_id = l.lot_id
WHERE l.lot_number = 3
ORDER BY w.wafer_number;
```

## 6. 다음 Phase와의 경계 (이번 Phase에서 하지 않는 것)

- SQLAlchemy Repository 작성 — Phase 5
- Agent Tool ↔ PostgreSQL 연결 — Phase 5 이후
- LLM이 SQL을 생성하게 하는 기능 — 계획에 없음(의도적으로 배제)
- Public BOSCH Dataset 실측값과 이 Mock MES 데이터 사이의 실제 인과관계 생성/주장 — 하지 않음
- Phase 3에서 발견한 MIXED Router 문제, 2차 LLM latency 병목 수정 — 보류
