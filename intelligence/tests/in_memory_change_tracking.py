"""테스트 대역 (naming-reference §9): 변경 기록 저장소의 메모리 구현. PostgreSQL 어댑터와 같은 의미."""

from datetime import datetime

from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind


class InMemoryChangeRepository:
    def __init__(self) -> None:
        self.changes: list[ChangeEvent] = []

    def add(self, change: ChangeEvent) -> None:
        self.changes.append(change)

    def list_key(self, kind: ChangeKind, key: str) -> list[ChangeEvent]:
        return sorted(
            (c for c in self.changes if c.kind is kind and c.key == key), key=lambda change: change.changed_at
        )

    def list_between(self, start: datetime, end: datetime) -> list[ChangeEvent]:
        return sorted(
            (c for c in self.changes if start <= c.changed_at <= end), key=lambda c: (c.changed_at, c.key)
        )
