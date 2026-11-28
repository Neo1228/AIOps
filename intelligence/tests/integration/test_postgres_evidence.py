"""V0004: Event 근거 저장, a7 판정·판단 보류(DEFERRED) 저장 제약, 판정 근거 요약(규칙 판) 왕복."""

from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from factories import T0, ingest_fixture_runs

from incident_intelligence.correlation.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident_root_cause import ROOT_CAUSE_RULE, CandidateSelection
from incident_intelligence.correlation.domain.judgment import (
    Decision,
    EvidenceRef,
    Judgment,
    JudgmentEvidence,
)
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    MetricSignalRef,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository

pytestmark = pytest.mark.integration


def _events(connection):
    repository = PostgresEventRepository(connection)
    ingest_fixture_runs(repository)
    return repository.list_events("r-fixture-b")


def test_evidence_repository_round_trips_and_replaces_run(connection):
    first, second, *_ = _events(connection)
    repository = PostgresEvidenceRepository(connection)
    traced = EventEvidence(
        first.event_id,
        "r-fixture-b",
        EvidenceKind.TRACE,
        RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout"),
        T0,
        0.25,
        trace_id="0971d5eace0748ccf10549bde9f74173",
        trace_link=TraceLink.EDGE_SPAN_TIME_MATCH,
        span_path=(SpanStep("aa00000000000001", "chat-api", "POST /v1/x", 10.5, True),),
        metric_signals=(
            MetricSignalRef("SERVER_ERROR", "chat-api", "metrics/b1-chat-api.prom", "x_count", 3.0),
        ),
    )
    absent = EventEvidence(
        second.event_id,
        "r-fixture-b",
        EvidenceKind.NONE,
        None,
        T0,
        0.1,
        absence_reason="trace_not_found; no_metric_signal",
    )

    repository.replace_run("r-fixture-b", [traced, absent])

    assert repository.list_run("r-fixture-b") == {first.event_id: traced, second.event_id: absent}
    assert repository.collected_run_ids() == {"r-fixture-b"}
    repository.replace_run("r-fixture-b", [absent])
    assert list(repository.list_run("r-fixture-b")) == [second.event_id]


def test_evidence_table_rejects_candidate_less_trace_evidence(connection):
    first, *_ = _events(connection)

    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO event_evidence (event_id, run_id, kind, processing_ms, collected_at, absence_reason) "
            "VALUES (%s, 'r-fixture-b', 'TRACE', 0, now(), NULL)",
            (first.event_id,),
        )


def test_judgment_accepts_a7_deferred_without_incident_and_rejects_deferred_with_incident(connection):
    first, second, *_ = _events(connection)
    insert = (
        "INSERT INTO judgment (judgment_id, event_id, method, fingerprint, decision, incident_id, processing_ms,"
        " judged_at, evidence) VALUES (%s, %s, 'a7', 'f', 'DEFERRED', %s, 0, %s, '{}'::jsonb)"
    )
    connection.execute(insert, (uuid4(), first.event_id, None, T0))

    connection.execute(
        "INSERT INTO incident (incident_id, method, fingerprint, run_id, status, detected_at) "
        "VALUES (%s, 'a7', 'f', 'r-fixture-b', 'DETECTED', %s)",
        (incident := uuid4(), T0 + timedelta(seconds=1)),
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(insert, (uuid4(), second.event_id, incident, T0))


def test_judgment_evidence_round_trips_incident_root_cause_selection_and_rule(connection):
    first, second, *_ = _events(connection)
    judgments = PostgresJudgmentRepository(connection)
    provider = RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
    conflict = JudgmentEvidence(
        None,
        EvidenceRef(EvidenceKind.TRACE, "0971d5eace0748ccf10549bde9f74173", ("aa00000000000001",)),
        event_candidate=provider,
        selection=CandidateSelection.CONFLICT,
        rule=ROOT_CAUSE_RULE,
    )
    legacy = JudgmentEvidence(provider, EvidenceRef(EvidenceKind.TRACE, "0971d5eace0748ccf10549bde9f74173"))
    connection.execute(
        "INSERT INTO incident (incident_id, method, fingerprint, run_id, status, detected_at) "
        "VALUES (%s, 'a7', 'f', 'r-fixture-b', 'DETECTED', %s)",
        (incident := uuid4(), T0),
    )
    for event, decision, incident_id, evidence in (
        (first, Decision.DEFERRED, None, conflict),
        (second, Decision.NEW, incident, legacy),
    ):
        judgments.add(
            Judgment(
                uuid4(),
                event.event_id,
                FingerprintMethod.A7,
                "f",
                decision,
                incident_id,
                None,
                0.0,
                T0,
                evidence=evidence,
            )
        )

    stored = {
        judged.event_id: judged.evidence for judged in judgments.list_judged_events(FingerprintMethod.A7)
    }

    assert stored == {first.event_id: conflict, second.event_id: legacy}  # 규칙 판 기록 없음 = v1 판정
