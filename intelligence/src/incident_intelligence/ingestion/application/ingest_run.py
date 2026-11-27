"""관측 디렉터리 1개의 오류 Event 수집 (멱등: run_id + source 중복 무시)."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID, uuid4

from incident_intelligence.ingestion.domain.event import Event, ObservationRun
from incident_intelligence.ingestion.domain.log_line import parse_load_record, parse_service_log_line
from incident_intelligence.ingestion.domain.selection import event_from_load_record, event_from_log_entry


@dataclass(frozen=True)
class SourceLine:
    """원본 줄 1개. location = 관측 디렉터리 기준 상대 경로(`logs/chat-api.log`), line_number 1부터."""

    location: str
    line_number: int
    text: str

    @property
    def source(self) -> str:
        return f"{self.location}:{self.line_number}"


@dataclass(frozen=True)
class RunObservations:
    """관측 디렉터리 원본. started_at·ended_at은 `run.json` 값(부재 시 None)."""

    run_id: str
    started_at: datetime | None
    ended_at: datetime | None
    service_log_lines: Iterable[tuple[str, SourceLine]]  # (기본 서비스 이름, 줄)
    load_lines: Iterable[SourceLine]


@dataclass(frozen=True)
class IngestionReport:
    run_id: str
    log_lines: int
    unparsed_log_lines: int
    load_records: int
    unparsed_load_lines: int
    error_events: int
    inserted: int

    @property
    def duplicates(self) -> int:
        return self.error_events - self.inserted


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


class IngestRun:
    def __init__(self, events: EventRepository, new_id: Callable[[], UUID] = uuid4) -> None:
        self._events = events
        self._new_id = new_id

    def execute(self, observations: RunObservations) -> IngestionReport:
        run_id = observations.run_id
        selected: list[Event] = []
        log_lines = unparsed_logs = 0
        for default_service, line in observations.service_log_lines:
            if not line.text.strip():
                continue
            log_lines += 1
            entry = parse_service_log_line(line.text, default_service)
            if entry is None:
                unparsed_logs += 1
                continue
            event = event_from_log_entry(entry, run_id, line.source, self._new_id)
            if event is not None:
                selected.append(event)
        load_records = unparsed_load = 0
        for line in observations.load_lines:
            if not line.text.strip():
                continue
            record = parse_load_record(line.text)
            if record is None:
                unparsed_load += 1
                continue
            load_records += 1
            event = event_from_load_record(record, run_id, line.source, self._new_id)
            if event is not None:
                selected.append(event)
        self._events.save_run(_run_of(observations, selected))
        inserted = self._events.add_events(selected)
        return IngestionReport(
            run_id=run_id,
            log_lines=log_lines,
            unparsed_log_lines=unparsed_logs,
            load_records=load_records,
            unparsed_load_lines=unparsed_load,
            error_events=len(selected),
            inserted=inserted,
        )


def _run_of(observations: RunObservations, events: list[Event]) -> ObservationRun:
    started_at = observations.started_at
    ended_at = observations.ended_at
    if started_at is None:
        if not events:
            raise ValueError(f"{observations.run_id}: run.json 시작 시각과 오류 Event 모두 부재")
        started_at = min(event.observed_at for event in events)
    if ended_at is None and events:
        ended_at = max(event.observed_at for event in events)
    return ObservationRun(observations.run_id, started_at, ended_at)
