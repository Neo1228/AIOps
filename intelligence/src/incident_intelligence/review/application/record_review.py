"""반복 판정 검토 기록 (P1-05). 검토 시간 = 판정 근거 표시(begin) ~ 결정 입력(complete)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.retrieval.application.ports import JudgedEvent, JudgmentRepository
from incident_intelligence.retrieval.domain.judgment import Decision
from incident_intelligence.review.domain.review import Review, ReviewOutcome

REVIEWABLE_DECISIONS = frozenset(decision for decision in Decision if decision.is_reviewable)


class ReviewRepository(Protocol):
    def add(self, review: Review) -> None: ...

    def find_by_judgment(self, judgment_id: UUID) -> Review | None: ...

    def list_by_method(self, method: FingerprintMethod) -> list[Review]: ...


class ReviewRejectedError(Exception):
    """검토 불가 판정: 부재, NEW·REPEAT 외 판정, 검토 완료."""


@dataclass(frozen=True)
class ReviewContext:
    """검토자에게 보여 주는 근거. past = REPEAT가 연결한 과거 Incident의 첫 Event."""

    judged: JudgedEvent
    past: JudgedEvent | None
    started_at: datetime


@dataclass(frozen=True)
class ReviewListing:
    judged: JudgedEvent
    review: Review | None


class RecordReview:
    def __init__(
        self,
        judgments: JudgmentRepository,
        reviews: ReviewRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        self._judgments = judgments
        self._reviews = reviews
        self._clock = clock
        self._new_id = new_id

    def list_judgments(
        self, method: FingerprintMethod, decisions: frozenset[Decision] = REVIEWABLE_DECISIONS
    ) -> list[ReviewListing]:
        reviews = {review.judgment_id: review for review in self._reviews.list_by_method(method)}
        judged_events = self._judgments.list_judged_events(method, decisions & REVIEWABLE_DECISIONS)
        return [ReviewListing(judged, reviews.get(judged.judgment_id)) for judged in judged_events]

    def begin(self, judgment_id: UUID) -> ReviewContext:
        judged = self._judgments.find_judged_event(judgment_id)
        if judged is None:
            raise ReviewRejectedError(f"판정 부재: {judgment_id}")
        if not judged.decision.is_reviewable:
            raise ReviewRejectedError(f"검토 대상 아님(NEW·REPEAT 한정): {judged.decision}")
        if self._reviews.find_by_judgment(judgment_id) is not None:
            raise ReviewRejectedError(f"검토 완료 판정: {judgment_id}")
        past = self._judgments.find_first_event_of_incident(judged.repeat_of) if judged.repeat_of else None
        return ReviewContext(judged, past, self._clock())

    def complete(self, context: ReviewContext, outcome: ReviewOutcome, reason: str, reviewer: str) -> Review:
        review = Review(
            review_id=self._new_id(),
            judgment_id=context.judged.judgment_id,
            outcome=outcome,
            reason=reason.strip(),
            reviewer=reviewer,
            started_at=context.started_at,
            ended_at=self._clock(),
        )
        self._reviews.add(review)
        return review
