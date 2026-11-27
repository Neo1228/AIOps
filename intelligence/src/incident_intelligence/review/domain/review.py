"""담당자 검토: 반복 판정(NEW·REPEAT)의 확정·기각과 검토 소요 시간."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID


class ReviewOutcome(StrEnum):
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class Review:
    review_id: UUID
    judgment_id: UUID
    outcome: ReviewOutcome
    reason: str
    reviewer: str
    started_at: datetime
    ended_at: datetime

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("검토 사유 필수")
        if not self.reviewer.strip():
            raise ValueError("검토자 필수")
        if self.ended_at < self.started_at:
            raise ValueError("ended_at은 started_at 이후")

    @property
    def duration(self) -> timedelta:
        return self.ended_at - self.started_at
