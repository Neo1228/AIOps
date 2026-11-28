import contextlib
from datetime import timedelta
from uuid import uuid4

import pytest
from factories import T0, TickingClock, make_event, make_run
from in_memory_correlation import InMemoryIncidentRepository, InMemoryJudgmentRepository
from in_memory_ingestion import InMemoryEventRepository
from in_memory_review import InMemoryReviewRepository

from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.ingestion.domain.event import ErrorCategory
from incident_intelligence.review.application.record_review import RecordReview, ReviewRejectedError
from incident_intelligence.review.domain.review import Review, ReviewOutcome

METHOD = FingerprintMethod.A2


@pytest.fixture
def judged():
    events = InMemoryEventRepository()
    incidents = InMemoryIncidentRepository()
    judgments = InMemoryJudgmentRepository(events)
    events.save_run(make_run("r-1", 0))
    events.add_events(
        [
            make_event("r-1", "logs/a.log:1", "timeout duration_ms=1"),
            make_event("r-1", "logs/a.log:2", "timeout duration_ms=2", observed_at=T0 + timedelta(seconds=1)),
            make_event("r-1", "load.jsonl:1", "x", "INVALID_MESSAGE", ErrorCategory.POLICY_REJECTION),
        ]
    )
    events.save_run(make_run("r-2", 10))
    events.add_events(
        [make_event("r-2", "logs/a.log:1", "timeout duration_ms=3", observed_at=T0 + timedelta(minutes=10))]
    )
    ClassifyEvents(events, incidents, incidents, judgments, contextlib.nullcontext).execute(METHOD)
    by_decision = {j.decision: j for j in judgments.list_judged_events(METHOD)}
    return judgments, by_decision


def test_list_shows_only_new_and_repeat_judgments_with_pending_reviews(judged):
    judgments, _ = judged
    use_case = RecordReview(judgments, InMemoryReviewRepository(judgments))

    listings = use_case.list_judgments(METHOD)

    assert [listing.judged.decision for listing in listings] == [Decision.NEW, Decision.REPEAT]
    assert all(listing.review is None for listing in listings)


def test_review_records_outcome_reason_and_duration_between_begin_and_complete(judged):
    judgments, by_decision = judged
    reviews = InMemoryReviewRepository(judgments)
    use_case = RecordReview(judgments, reviews, clock=TickingClock(step=timedelta(seconds=42)))

    context = use_case.begin(by_decision[Decision.REPEAT].judgment_id)
    review = use_case.complete(context, ReviewOutcome.REJECTED, "  different downstream  ", "oncall")

    assert context.past is not None
    assert context.past.judgment_id == by_decision[Decision.NEW].judgment_id
    assert review.outcome is ReviewOutcome.REJECTED
    assert review.reason == "different downstream"
    assert review.duration == timedelta(seconds=42)
    assert reviews.find_by_judgment(context.judged.judgment_id) == review
    listed = {listing.judged.judgment_id: listing.review for listing in use_case.list_judgments(METHOD)}
    assert listed[context.judged.judgment_id] == review


@pytest.mark.parametrize("decision", [Decision.ATTACHED, Decision.IGNORED])
def test_begin_rejects_when_judgment_is_not_new_or_repeat(judged, decision):
    judgments, by_decision = judged
    use_case = RecordReview(judgments, InMemoryReviewRepository(judgments))

    with pytest.raises(ReviewRejectedError):
        use_case.begin(by_decision[decision].judgment_id)


def test_begin_rejects_when_judgment_missing_or_already_reviewed(judged):
    judgments, by_decision = judged
    use_case = RecordReview(judgments, InMemoryReviewRepository(judgments))
    new = by_decision[Decision.NEW].judgment_id
    use_case.complete(use_case.begin(new), ReviewOutcome.CONFIRMED, "first occurrence", "oncall")

    with pytest.raises(ReviewRejectedError):
        use_case.begin(new)
    with pytest.raises(ReviewRejectedError):
        use_case.begin(uuid4())


@pytest.mark.parametrize(
    ("reason", "reviewer", "ended_offset"),
    [(" ", "oncall", 1), ("ok", "", 1), ("ok", "oncall", -1)],
)
def test_review_rejects_blank_reason_blank_reviewer_or_reversed_time(reason, reviewer, ended_offset):
    with pytest.raises(ValueError):
        Review(
            uuid4(),
            uuid4(),
            ReviewOutcome.CONFIRMED,
            reason,
            reviewer,
            T0,
            T0 + timedelta(seconds=ended_offset),
        )
