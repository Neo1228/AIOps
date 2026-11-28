"""ingestion 포트: 수집 단위·오류 Event 저장소."""

from typing import Protocol

from incident_intelligence.ingestion.domain.event import Event, ObservationRun


class EventRepository(Protocol):
    def save_run(self, run: ObservationRun) -> None: ...

    def add_events(self, events: list[Event]) -> int:
        """새로 저장한 Event 수 반환. 같은 (run_id, source)는 무시."""
        ...

    def list_runs(self) -> list[ObservationRun]:
        """started_at 오름차순."""
        ...

    def list_events(self, run_id: str) -> list[Event]:
        """observed_at, source 오름차순."""
        ...
