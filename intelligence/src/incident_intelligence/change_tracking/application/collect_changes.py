"""변경 기록 수집 (P3-01): 출처별 변경 → 같은 변경 판정 → 새 변경만 저장 (재실행 멱등)."""

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from incident_intelligence.change_tracking.application.ports import ChangeRepository
from incident_intelligence.change_tracking.domain.change import ChangeEvent


@dataclass(frozen=True)
class CollectChangesReport:
    read: int
    inserted: int
    duplicates: int


class CollectChanges:
    def __init__(
        self, changes: ChangeRepository, transaction: Callable[[], AbstractContextManager[object]]
    ) -> None:
        self._changes = changes
        self._transaction = transaction

    def execute(self, incoming: Iterable[ChangeEvent]) -> CollectChangesReport:
        read = inserted = 0
        with self._transaction():
            known: dict[tuple[str, str], list[ChangeEvent]] = {}
            for change in incoming:
                read += 1
                group = (change.kind.value, change.key)
                if group not in known:
                    known[group] = self._changes.list_key(change.kind, change.key)
                if any(change.is_same_change(existing) for existing in known[group]):
                    continue
                self._changes.add(change)
                known[group].append(change)
                inserted += 1
        return CollectChangesReport(read, inserted, read - inserted)
