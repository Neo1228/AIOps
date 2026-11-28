from datetime import timedelta

import psycopg
import pytest
from factories import TickingClock, ingest_fixture_runs

from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.retrieval.adapters.postgres_exact_fingerprint_incident_matcher import (
    PostgresExactFingerprintIncidentMatcher,
)
from incident_intelligence.review.adapters.postgres_review_repository import PostgresReviewRepository
from incident_intelligence.review.application.record_review import RecordReview
from incident_intelligence.review.domain.review import ReviewOutcome

pytestmark = pytest.mark.integration


def classify(connection: psycopg.Connection) -> ClassifyEvents:
    return ClassifyEvents(
        events=PostgresEventRepository(connection),
        incidents=PostgresIncidentRepository(connection),
        matcher=PostgresExactFingerprintIncidentMatcher(connection),
        judgments=PostgresJudgmentRepository(connection),
        transaction=connection.transaction,
    )


def test_review_is_stored_once_and_blocks_reset_of_reviewed_method(connection):
    ingest_fixture_runs(PostgresEventRepository(connection))
    use_case = classify(connection)
    use_case.execute(FingerprintMethod.A2)
    judgments = PostgresJudgmentRepository(connection)
    reviews = PostgresReviewRepository(connection)
    record = RecordReview(judgments, reviews, clock=TickingClock(step=timedelta(seconds=30)))
    repeat = next(
        listing.judged
        for listing in record.list_judgments(FingerprintMethod.A2)
        if listing.judged.decision is Decision.REPEAT
    )

    context = record.begin(repeat.judgment_id)
    review = record.complete(context, ReviewOutcome.REJECTED, "edge symptom only", "oncall")

    assert context.past is not None and context.past.run_id == "r-fixture-b"
    assert reviews.find_by_judgment(repeat.judgment_id) == review
    assert reviews.list_by_method(FingerprintMethod.A2) == [review]
    assert review.duration == timedelta(seconds=30)
    with pytest.raises(psycopg.errors.UniqueViolation):
        reviews.add(review)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        use_case.reset(FingerprintMethod.A2)
