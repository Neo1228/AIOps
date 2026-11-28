import pytest

from incident_intelligence.persistence.schema_migrator import MigrationError, migrate

pytestmark = pytest.mark.integration


def test_migrate_applies_nothing_when_schema_is_current(connection):
    assert migrate(connection) == []


def test_migrate_fails_when_applied_file_changes(connection, tmp_path):
    probe = tmp_path / "V9001__probe.sql"
    probe.write_text("CREATE TABLE migration_probe (id integer);")
    assert [m.version for m in migrate(connection, tmp_path)] == [9001]
    probe.write_text("CREATE TABLE migration_probe (id bigint);")

    with pytest.raises(MigrationError):
        migrate(connection, tmp_path)


def test_migrate_rolls_back_file_when_sql_fails(connection, tmp_path):
    (tmp_path / "V9002__broken.sql").write_text(
        "CREATE TABLE half_applied (id integer); SELECT * FROM missing_table;"
    )

    with pytest.raises(Exception):  # noqa: B017 — psycopg 오류 종류 무관, 롤백 여부만 검증
        migrate(connection, tmp_path)

    assert connection.execute("SELECT to_regclass('half_applied')").fetchone() == (None,)
    assert connection.execute("SELECT count(*) FROM schema_migration WHERE version = 9002").fetchone() == (0,)
