"""DB 통합 테스트 공용 픽스처. Compose intelligence-db(localhost:5433) 필수, 미연결 시 실패(건너뛰기 금지).

테스트마다 임시 스키마(`it_<난수>`) 생성 후 삭제. 실데이터(public 스키마) 미접촉.
"""

from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from incident_intelligence.persistence.database import connect, database_url
from incident_intelligence.persistence.schema_migrator import migrate


@pytest.fixture
def schema():
    """빈 임시 스키마 이름. 테스트 종료 시 CASCADE 삭제."""
    name = f"it_{uuid4().hex[:12]}"
    try:
        admin = connect()
    except psycopg.OperationalError as error:
        pytest.fail(f"PostgreSQL 연결 실패({database_url()}). 선행: make up 또는 make intel-db — {error}")
    with admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            yield name
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@pytest.fixture
def connection(schema):
    """마이그레이션을 적용한 임시 스키마 연결."""
    with connect(schema=schema) as scoped:
        migrate(scoped)
        yield scoped
