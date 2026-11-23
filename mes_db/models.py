"""mes_db/schema.sql의 6개 테이블을 SQLAlchemy 2.x Declarative Model로 매핑한다.

schema.sql이 DB 구조의 기준(Source of Truth)이다. 이 파일은 그 구조를 Python에서
쓰기 위한 매핑일 뿐이며, SQLAlchemy가 스키마를 새로 만들거나 바꾸지 않는다(이
프로젝트는 Base.metadata.create_all()을 쓰지 않는다 - 테이블 생성/변경은 항상
schema.sql로만 한다).

컬럼명/타입/PK/FK/NOT NULL/UNIQUE 제약은 schema.sql과 1:1로 맞췄다. 컬럼을
추가하거나 제약을 느슨하게 만들지 않았다.
"""

from __future__ import annotations

import datetime

from sqlalchemy import (
    TIMESTAMP,
    Date,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Equipment(Base):
    __tablename__ = "equipment"

    equipment_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    equipment_name: Mapped[str] = mapped_column(String(100), nullable=False)
    equipment_type: Mapped[str] = mapped_column(String(50), nullable=False)
    chamber_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    install_date: Mapped[datetime.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))


class Recipe(Base):
    __tablename__ = "recipe"

    recipe_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    recipe_name: Mapped[str] = mapped_column(String(100), nullable=False)
    process_type: Mapped[str] = mapped_column(String(50), nullable=False, default="BOSCH_DRIE")
    target_etch_depth_um: Mapped[float | None] = mapped_column(Numeric(8, 3))
    version: Mapped[str] = mapped_column(String(10), nullable=False, default="1.0")
    effective_from: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))


class Lot(Base):
    __tablename__ = "lot"

    lot_id: Mapped[int] = mapped_column(primary_key=True)
    lot_number: Mapped[int] = mapped_column(nullable=False, unique=True)
    equipment_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("equipment.equipment_id"), nullable=False
    )
    recipe_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("recipe.recipe_id"), nullable=False
    )
    process_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    scenario_tag: Mapped[str] = mapped_column(String(40), nullable=False, default="NORMAL")
    lot_status: Mapped[str] = mapped_column(String(20), nullable=False, default="COMPLETED")
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))


class Wafer(Base):
    __tablename__ = "wafer"
    __table_args__ = (UniqueConstraint("lot_id", "wafer_number"),)

    wafer_id: Mapped[int] = mapped_column(primary_key=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("lot.lot_id"), nullable=False)
    wafer_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    wafer_slot_status: Mapped[str] = mapped_column(String(20), nullable=False, default="PROCESSED")
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))


class EquipmentEvent(Base):
    __tablename__ = "equipment_event"

    event_id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[str] = mapped_column(
        String(20), ForeignKey("equipment.equipment_id"), nullable=False
    )
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("lot.lot_id"))
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="WARNING")
    event_timestamp: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))


class YieldHistory(Base):
    __tablename__ = "yield_history"

    yield_id: Mapped[int] = mapped_column(primary_key=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("lot.lot_id"), nullable=False, unique=True)
    total_wafers: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    good_wafers: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    yield_rate_percent: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    data_provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="MOCK_GENERATED")
    created_at: Mapped[datetime.datetime] = mapped_column(TIMESTAMP(timezone=True))
