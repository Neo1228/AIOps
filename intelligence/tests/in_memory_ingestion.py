"""테스트 대역 (naming-reference §9): Event 저장소의 메모리 구현."""

from incident_intelligence.ingestion.domain.event import Event, ObservationRun


class InMemoryEventRepository:
    def __init__(self) -> None:
        self.runs: dict[str, ObservationRun] = {}
        self.events: dict[tuple[str, str], Event] = {}

    def save_run(self, run: ObservationRun) -> None:
        self.runs[run.run_id] = run

    def add_events(self, events: list[Event]) -> int:
        inserted = 0
        for event in events:
            key = (event.run_id, event.source)
            if key not in self.events:
                self.events[key] = event
                inserted += 1
        return inserted

    def list_runs(self) -> list[ObservationRun]:
        return sorted(self.runs.values(), key=lambda run: (run.started_at, run.run_id))

    def list_events(self, run_id: str) -> list[Event]:
        selected = [event for event in self.events.values() if event.run_id == run_id]
        return sorted(selected, key=lambda event: (event.observed_at, event.source))
