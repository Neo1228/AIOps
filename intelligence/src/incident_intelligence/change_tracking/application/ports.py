"""change_tracking 포트: 변경 기록 저장소와 변경 출처(실행별 변경 기록, SSM 파라미터 이력)."""

from datetime import datetime
from typing import Protocol

from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind


class ChangeRepository(Protocol):
    def add(self, change: ChangeEvent) -> None: ...

    def list_key(self, kind: ChangeKind, key: str) -> list[ChangeEvent]:
        """같은 항목의 저장된 변경 전체 (같은 변경 판정용)."""
        ...

    def list_between(self, start: datetime, end: datetime) -> list[ChangeEvent]:
        """변경 시각 ∈ [start, end], 변경 시각 오름차순."""
        ...


class RunChangeLogSource(Protocol):
    def read_changes(self, run_id: str) -> list[ChangeEvent] | None:
        """실행 1개의 변경 기록. 파일 부재(기록 도입 전 실행)면 None."""
        ...


class ParameterHistorySource(Protocol):
    def read_changes(self) -> list[ChangeEvent]:
        """경로 아래 파라미터 전체의 보존된 버전 이력."""
        ...
