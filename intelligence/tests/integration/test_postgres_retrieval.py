from collections import Counter
from datetime import timedelta

import psycopg
import pytest
from factories import T0, ingest_fixture_runs, make_event, make_run

from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.application.incident_repository import ConcurrentStatusChangeError
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.retrieval.adapters.postgres_exact_fingerprint_incident_matcher import (
    PostgresExactFingerprintIncidentMatcher,
)
from incident_intelligence.retrieval.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.retrieval.application.classify_events import ClassifyEvents
from incident_intelligence.retrieval.application.export_judgments import EXPORT_FIELDS, export_judgments

pytestmark = pytest.mark.integration


def classify(connection: psycopg.Connection) -> ClassifyEvents:
    return ClassifyEvents(
        events=PostgresEventRepository(connection),
        incidents=PostgresIncidentRepository(connection),
        matcher=PostgresExactFingerprintIncidentMatcher(connection),
        judgments=PostgresJudgmentRepository(connection),
        transaction=connection.transaction,
    )


def test_classify_with_postgres_matches_expected_decisions_and_resolves_incidents(connection):
    ingest_fixture_runs(PostgresEventRepository(connection))

    classify(connection).execute(FingerprintMethod.A2)

    records = export_judgments(PostgresJudgmentRepository(connection), FingerprintMethod.A2)
    assert Counter(record["decision"] for record in records) == {
        "NEW": 4,
        "REPEAT": 2,
        "ATTACHED": 4,
        "IGNORED": 1,
    }
    assert all(tuple(record) == EXPORT_FIELDS for record in records)
    assert [record["run_id"] for record in records[:5]] == ["r-fixture-b"] * 5
    statuses = connection.execute("SELECT DISTINCT status FROM incident").fetchall()
    assert statuses == [("RESOLVED",)]
    history = connection.execute(
        "SELECT from_status, to_status, count(*) FROM incident_status_history GROUP BY 1, 2 ORDER BY 1 NULLS FIRST"
    ).fetchall()
    assert history == [(None, "DETECTED", 6), ("DETECTED", "RESOLVED", 6)]  # NEW 4 + REPEAT 2


def test_matcher_returns_most_recent_resolved_incident_only(connection):
    events = PostgresEventRepository(connection)
    incidents = PostgresIncidentRepository(connection)
    matcher = PostgresExactFingerprintIncidentMatcher(connection)
    for index in range(3):
        events.save_run(make_run(f"r-{index}", index * 10))
    older = Incident.detect(make_event().event_id, FingerprintMethod.A1, "fp", "r-0", T0)
    newer = Incident.detect(
        make_event().event_id, FingerprintMethod.A1, "fp", "r-1", T0 + timedelta(minutes=10)
    )
    open_one = Incident.detect(
        make_event().event_id, FingerprintMethod.A1, "fp", "r-2", T0 + timedelta(minutes=20)
    )
    for incident in (older, newer, open_one):
        incidents.add(incident, "test")
    for incident in (older, newer):
        incident.resolve(incident.detected_at + timedelta(minutes=1))
        incidents.record_transition(incident, IncidentStatus.DETECTED, "test", incident.detected_at)

    found = matcher.find_past_incident(FingerprintMethod.A1, "fp")

    assert found is not None and found.incident_id == newer.incident_id
    assert matcher.find_past_incident(FingerprintMethod.A2, "fp") is None
    assert matcher.find_past_incident(FingerprintMethod.A1, "other") is None


def test_record_transition_fails_when_stored_status_differs(connection):
    PostgresEventRepository(connection).save_run(make_run("r-0", 0))
    incidents = PostgresIncidentRepository(connection)
    incident = Incident.detect(make_event().event_id, FingerprintMethod.A1, "fp", "r-0", T0)
    incidents.add(incident, "test")
    incident.resolve(T0)
    incidents.record_transition(incident, IncidentStatus.DETECTED, "test", T0)

    with pytest.raises(ConcurrentStatusChangeError):
        incidents.record_transition(incident, IncidentStatus.DETECTED, "again", T0)


def test_reset_then_execute_rebuilds_judgments_when_no_reviews(connection):
    ingest_fixture_runs(PostgresEventRepository(connection))
    use_case = classify(connection)
    use_case.execute(FingerprintMethod.A1)

    use_case.reset(FingerprintMethod.A1)
    report = use_case.execute(FingerprintMethod.A1)

    assert report.runs == ["r-fixture-b", "r-fixture-a"]
    count = connection.execute("SELECT count(*) FROM judgment WHERE method = 'a1'").fetchone()
    assert count == (11,)
