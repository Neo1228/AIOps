"""변경 기록 저장소 (PostgreSQL `change_event`, V0006)."""

from datetime import datetime
from typing import Any

import psycopg

from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind, ChangeSource

COLUMNS = (
    "change_id, kind, target_service, key, previous_value, new_value, version, changed_at, actor, source, "
    "source_ref"
)


class PostgresChangeRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def add(self, change: ChangeEvent) -> None:
        self._connection.execute(
            f"INSERT INTO change_event ({COLUMNS}) VALUES ({', '.join(['%s'] * 11)})",
            (
                change.change_id,
                change.kind.value,
                change.target_service,
                change.key,
                change.previous_value,
                change.new_value,
                change.version,
                change.changed_at,
                change.actor,
                change.source.value,
                change.source_ref,
            ),
        )

    def list_key(self, kind: ChangeKind, key: str) -> list[ChangeEvent]:
        rows = self._connection.execute(
            f"SELECT {COLUMNS} FROM change_event WHERE kind = %s AND key = %s ORDER BY changed_at",
            (kind.value, key),
        ).fetchall()
        return [_change(row) for row in rows]

    def list_between(self, start: datetime, end: datetime) -> list[ChangeEvent]:
        rows = self._connection.execute(
            f"SELECT {COLUMNS} FROM change_event WHERE changed_at BETWEEN %s AND %s ORDER BY changed_at, key",
            (start, end),
        ).fetchall()
        return [_change(row) for row in rows]


def _change(row: tuple[Any, ...]) -> ChangeEvent:
    change_id, kind, service, key, previous, new, version, changed_at, actor, source, source_ref = row
    return ChangeEvent(
        change_id=change_id,
        kind=ChangeKind(kind),
        target_service=service,
        key=key,
        previous_value=previous,
        new_value=new,
        version=int(version) if version is not None else None,
        changed_at=changed_at,
        actor=actor,
        source=ChangeSource(source),
        source_ref=source_ref,
    )
