"""테스트 입력 생성."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from incident_intelligence.ingestion.adapters.run_directory import RunDirectoryReader
from incident_intelligence.ingestion.application.ingest_run import IngestRun
from incident_intelligence.ingestion.application.ports import EventRepository
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event, ObservationRun

FIXTURE_RUNS = Path(__file__).parent / "fixtures" / "runs"
T0 = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def make_event(
    run_id: str = "r-1",
    source: str = "logs/chat-api.log:1",
    message: str = "assistant_message_outcome_unknown duration_ms=2134",
    error_code: str | None = "UPSTREAM_TIMEOUT",
    category: ErrorCategory | None = ErrorCategory.SYSTEM_FAILURE,
    service: str = "chat-api",
    observed_at: datetime = T0,
    logger: str | None = "aiops.target.chat.conversation.application.ConversationService",
    exception_class: str | None = None,
    event_id: UUID | None = None,
    trace_id: str | None = None,
    http_status: int | None = None,
    level: str | None = "WARN",
) -> Event:
    return Event(
        event_id=event_id or uuid4(),
        run_id=run_id,
        source=source,
        observed_at=observed_at,
        service=service,
        message=message,
        level=level,
        logger=logger,
        error_code=error_code,
        category=category,
        exception_class=exception_class,
        trace_id=trace_id,
        http_status=http_status,
    )


def make_run(run_id: str, offset_minutes: int) -> ObservationRun:
    started = T0 + timedelta(minutes=offset_minutes)
    return ObservationRun(run_id, started, started + timedelta(minutes=2))


class TickingClock:
    """호출마다 step만큼 진행하는 시계."""

    def __init__(self, start: datetime = T0, step: timedelta = timedelta(seconds=1)) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> datetime:
        current = self.now
        self.now += self.step
        return current


def ingest_fixture_runs(events: EventRepository) -> None:
    """고정 관측 run 2개 수집. r-fixture-b가 먼저 시작 (13:46 < 14:00)."""
    reader = RunDirectoryReader(FIXTURE_RUNS)
    for run_id in ("r-fixture-a", "r-fixture-b"):
        IngestRun(events).execute(reader.read(run_id))
