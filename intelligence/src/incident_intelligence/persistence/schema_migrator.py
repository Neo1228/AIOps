"""버전별 SQL 마이그레이션 실행기 (ADR-0013).

- 파일 이름: `V<번호>__<설명>.sql`, 번호 오름차순 적용
- 적용 이력: `schema_migration`(version, description, checksum, applied_at)
- 적용된 파일의 내용 변경은 체크섬 불일치 오류 (적용 후 편집 금지, 새 버전 추가)
- 파일 1개 = 트랜잭션 1개. 이력 테이블 잠금으로 동시 실행 직렬화
"""

import hashlib
import re
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable

import psycopg

MIGRATION_FILE = re.compile(r"^V(?P<version>\d+)__(?P<description>[a-z0-9_]+)\.sql$")

CREATE_HISTORY = """
CREATE TABLE IF NOT EXISTS schema_migration (
    version     integer PRIMARY KEY,
    description text NOT NULL,
    checksum    text NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now()
)
"""


class MigrationError(Exception):
    """마이그레이션 파일 형식 오류 또는 적용 이력과 파일 내용 불일치."""


@dataclass(frozen=True)
class Migration:
    version: int
    description: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def bundled_migrations() -> Traversable:
    return resources.files("incident_intelligence.persistence") / "migrations"


def load_migrations(directory: Traversable) -> list[Migration]:
    migrations: dict[int, Migration] = {}
    for entry in directory.iterdir():
        if not entry.name.endswith(".sql"):
            continue
        match = MIGRATION_FILE.match(entry.name)
        if match is None:
            raise MigrationError(f"파일 이름 형식 불일치(V<번호>__<설명>.sql): {entry.name}")
        version = int(match["version"])
        if version in migrations:
            raise MigrationError(f"버전 중복: {version}")
        migrations[version] = Migration(version, match["description"], entry.read_text(encoding="utf-8"))
    return [migrations[v] for v in sorted(migrations)]


def migrate(connection: psycopg.Connection, directory: Traversable | None = None) -> list[Migration]:
    """미적용 마이그레이션을 적용하고 적용한 목록을 반환."""
    available = load_migrations(directory or bundled_migrations())
    applied: list[Migration] = []
    connection.execute(CREATE_HISTORY)
    for migration in available:
        with connection.transaction():
            connection.execute("LOCK TABLE schema_migration IN EXCLUSIVE MODE")
            row = connection.execute(
                "SELECT checksum FROM schema_migration WHERE version = %s", (migration.version,)
            ).fetchone()
            if row is not None:
                if row[0] != migration.checksum:
                    raise MigrationError(
                        f"V{migration.version} 적용 후 파일 변경 감지(체크섬 불일치). 새 버전 파일로 추가"
                    )
                continue
            connection.execute(migration.sql)
            connection.execute(
                "INSERT INTO schema_migration (version, description, checksum) VALUES (%s, %s, %s)",
                (migration.version, migration.description, migration.checksum),
            )
            applied.append(migration)
    return applied
