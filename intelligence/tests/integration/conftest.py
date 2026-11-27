"""DB 통합 테스트 공용 픽스처. Compose PostgreSQL(intelligence DB) 필수, 미연결 시 실패(건너뛰기 금지).

테스트마다 임시 스키마(`it_<난수>`)에 마이그레이션 적용 후 삭제. 실데이터(public 스키마) 미접촉.
"""

from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from incident_intelligence.support.database import connect, database_url
from incident_intelligence.support.schema_migrator import migrate


@pytest.fixture
def connection():
    schema = f"it_{uuid4().hex[:12]}"
    try:
        admin = connect()
    except psycopg.OperationalError as error:
        pytest.fail(f"PostgreSQL 연결 실패({database_url()}). 선행: make up — {error}")
    with admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with connect(schema=schema) as scoped:
                migrate(scoped)
                yield scoped
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
