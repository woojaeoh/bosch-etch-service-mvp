from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# DB 연결 정보는 환경변수로만 받는다. 비밀번호/호스트를 production 코드에
# 하드코딩하지 않는다 - 기본값은 mes_db/README.md의 docker run 예시와 동일한
# 로컬 개발용 값일 뿐, 실제 운영 환경에서는 MES_DB_URL을 반드시 지정해야 한다.
#
# 예: MES_DB_URL=postgresql+psycopg://bosch_mes:bosch_mes_dev_pw@localhost:5432/bosch_mes
_DEFAULT_LOCAL_DEV_URL = (
    "postgresql+psycopg://bosch_mes:bosch_mes_dev_pw@localhost:5432/bosch_mes"
)


def get_db_url() -> str:
    return os.environ.get("MES_DB_URL", _DEFAULT_LOCAL_DEV_URL)


# Engine: SQLAlchemy가 실제 DB 커넥션 풀을 관리하는 객체. 프로세스당 하나만
# 만들어 재사용한다(매 호출마다 새로 만들지 않음). pool_pre_ping=True로 끊어진
# 커넥션을 자동으로 감지해 재연결한다(Docker 컨테이너가 재시작되는 개발 환경에서
# 필요한 안전장치).
engine = create_engine(get_db_url(), pool_pre_ping=True, future=True)

# Session factory: 매 요청/조회마다 engine에서 새 Session을 만들어 쓰기 위한
# 공장. Session 자체는 "현재 진행 중인 하나의 DB 작업 단위"를 나타내며, 매번
# 새로 만들고 쓰고 닫는다(재사용하지 않음 - SQLAlchemy의 기본 권장 패턴).
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_session() -> Session:
    """새 Session을 하나 만들어 반환한다. 호출자가 with문 또는 try/finally로 닫아야 한다."""
    return SessionLocal()
