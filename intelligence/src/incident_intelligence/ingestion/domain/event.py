"""수집 단위와 오류 Event."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class ErrorCategory(StrEnum):
    """오류 분류 (contracts/http/common.yaml `ErrorCategory`)."""

    POLICY_REJECTION = "POLICY_REJECTION"
    SYSTEM_FAILURE = "SYSTEM_FAILURE"


@dataclass(frozen=True)
class ObservationRun:
    """관측 디렉터리 1개(`experiments/runs/<run_id>`). run_id 외 장애 정보 미보유."""

    run_id: str
    started_at: datetime
    ended_at: datetime | None

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id 필수")
        if self.started_at.tzinfo is None:
            raise ValueError("started_at은 시간대 포함 시각")
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at은 started_at 이후")


@dataclass(frozen=True)
class Event:
    """선택 규칙(`selection`)을 통과한 오류 Event 1건. source = 원본 위치(`logs/chat-api.log:123`)."""

    event_id: UUID
    run_id: str
    source: str
    observed_at: datetime
    service: str
    message: str
    level: str | None = None
    logger: str | None = None
    error_code: str | None = None
    category: ErrorCategory | None = None
    trace_id: str | None = None
    exception_class: str | None = None
    http_status: int | None = None

    def __post_init__(self) -> None:
        if not self.source:
            raise ValueError("source 필수")
        if not self.service:
            raise ValueError("service 필수")
        if self.observed_at.tzinfo is None:
            raise ValueError("observed_at은 시간대 포함 시각")
