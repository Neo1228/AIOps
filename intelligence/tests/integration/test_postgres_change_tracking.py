"""V0006: 변경 기록 저장(change_event), 같은 변경 판정 수집, 후보 구간 조회."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest

from incident_intelligence.change_tracking.adapters.postgres_change_repository import PostgresChangeRepository
from incident_intelligence.change_tracking.application.collect_changes import CollectChanges
from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind, ChangeSource

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
POOL = "/aiops/target/usage-service/db-max-pool-size"


def change(
    at: datetime, version: int | None, source: ChangeSource = ChangeSource.RUN_CHANGE_LOG
) -> ChangeEvent:
    return ChangeEvent(
        change_id=uuid4(),
        kind=ChangeKind.SSM_PARAMETER,
        target_service="usage-service",
        key=POOL,
        previous_value="10",
        new_value="2",
        version=version,
        changed_at=at,
        actor=None,
        source=source,
        source_ref="r-1/changes.jsonl:1",
    )


def test_collected_changes_round_trip_and_window_query(connection):
    repository = PostgresChangeRepository(connection)
    use_case = CollectChanges(repository, connection.transaction)

    first = use_case.execute([change(T0, 26), change(T0 + timedelta(seconds=90), 27)])
    second = use_case.execute([change(T0 + timedelta(seconds=0.3), 26, ChangeSource.SSM_PARAMETER_HISTORY)])

    assert (first.inserted, second.inserted, second.duplicates) == (2, 0, 1)
    stored = repository.list_key(ChangeKind.SSM_PARAMETER, POOL)
    assert [(c.version, c.source) for c in stored] == [
        (26, ChangeSource.RUN_CHANGE_LOG),
        (27, ChangeSource.RUN_CHANGE_LOG),
    ]
    assert stored[0].changed_at == T0
    assert [
        c.version for c in repository.list_between(T0 - timedelta(seconds=1), T0 + timedelta(seconds=60))
    ] == [26]


def test_change_event_rejects_invalid_version(connection):
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO change_event (change_id, kind, target_service, key, new_value, version, changed_at, "
            "source, source_ref) VALUES (%s, 'ssm-parameter', 'usage-service', %s, '2', 0, %s, 'RUN_CHANGE_LOG', 'x')",
            (uuid4(), POOL, T0),
        )
