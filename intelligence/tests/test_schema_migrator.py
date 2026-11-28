import pytest

from incident_intelligence.persistence.schema_migrator import (
    MigrationError,
    bundled_migrations,
    load_migrations,
)


def test_load_migrations_orders_by_version_when_files_are_unordered(tmp_path):
    (tmp_path / "V0010__later.sql").write_text("SELECT 10;")
    (tmp_path / "V0002__earlier.sql").write_text("SELECT 2;")
    (tmp_path / "README.txt").write_text("ignored")

    migrations = load_migrations(tmp_path)

    assert [(m.version, m.description) for m in migrations] == [(2, "earlier"), (10, "later")]


@pytest.mark.parametrize("names", [["V1_missing_double_underscore.sql"], ["V1__a.sql", "V001__b.sql"]])
def test_load_migrations_fails_when_name_malformed_or_version_duplicated(tmp_path, names):
    for name in names:
        (tmp_path / name).write_text("SELECT 1;")

    with pytest.raises(MigrationError):
        load_migrations(tmp_path)


def test_checksum_changes_when_sql_changes(tmp_path):
    path = tmp_path / "V1__a.sql"
    path.write_text("SELECT 1;")
    before = load_migrations(tmp_path)[0].checksum
    path.write_text("SELECT 2;")

    assert load_migrations(tmp_path)[0].checksum != before


def test_bundled_migrations_are_contiguous_from_one():
    versions = [migration.version for migration in load_migrations(bundled_migrations())]

    assert versions == list(range(1, len(versions) + 1))
