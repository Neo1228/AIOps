"""V0011 감사 기록 + 감지 → 알림 큐 → Worker 실시간 근거·a7 판정 → Incident → 사람 호출 정책 (P7-01·P7-02)."""

from datetime import timedelta

import pytest
from otlp_fixtures import pool_timeout_trace
from test_monitoring import SETTINGS, STEP, T0, FakeMetrics, FixedTraces, spans_of

from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.alert_processing.application.work_queue import AlertWorker, WorkOutcome
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.evidence.domain.evidence import EvidenceKind, TraceLink
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.live_evidence import LiveEvidence
from incident_intelligence.monitoring.application.triage_incidents import TriageIncidents
from incident_intelligence.monitoring.application.watch import Watch
from incident_intelligence.monitoring.domain.detection import Detector, Signal
from incident_intelligence.monitoring.domain.triage import Action, Reason

pytestmark = pytest.mark.integration


def detect_and_work(connection, values: list[float], now, traces) -> None:
    alerts = PostgresAlertRepository(connection)
    monitoring = PostgresMonitoringRepository(connection)
    watch = Watch(
        FakeMetrics({Signal.POOL_PENDING: values}),
        monitoring,
        QueuedIngest(alerts, backlog_limit=None, clock=lambda: T0),
        ObservationRun("watch-it", T0, None),
        STEP,
        timedelta(minutes=5),
        Detector(SETTINGS),
        signals=[Signal.POOL_PENDING],
        clock=lambda: now,
    )
    assert len(watch.tick()) == 1
    worker = AlertWorker(alerts, AnalyzeGroup(alerts, LiveEvidence(monitoring, FixedTraces(traces))), "w1")
    while worker.run_once() is not WorkOutcome.IDLE:
        pass


def test_detection_to_incident_and_paging_policy(connection):
    monitoring = PostgresMonitoringRepository(connection)
    pages = []
    triage = TriageIncidents(monitoring, pages.append)
    pool = [spans_of(pool_timeout_trace("d" * 32, T0, "dd"))]

    detect_and_work(connection, [0, 0, 0, 0, 0, 4, 4, 4], T0 + STEP * 7, pool)
    first = triage.run()
    assert [(d.action, d.reason) for d in first] == [(Action.PAGE, Reason.NEW_SIGNATURE.value)]
    assert triage.run() == []

    detect_and_work(connection, [0] * 40 + [0, 0, 0, 0, 0, 4, 4, 4], T0 + STEP * 47, pool)
    second = triage.run()
    assert [(d.action, d.reason, d.repeat_of) for d in second] == [
        (Action.AUTO_CLOSE, Reason.REPEAT_SIGNATURE.value, first[0].incident_id)
    ]
    assert pages == first

    event_ids = [
        row[0]
        for row in connection.execute("SELECT event_id FROM event WHERE run_id = 'watch-it'").fetchall()
    ]
    evidences = PostgresEvidenceRepository(connection).list_events(event_ids)
    assert {(e.kind, e.trace_link) for e in evidences.values()} == {
        (EvidenceKind.TRACE, TraceLink.ANOMALY_WINDOW)
    }

    document = monitoring.export()
    assert len(document["alerts"]) == 2
    # Phase 5 a7 판정: 다른 그룹의 같은 a7 지문 = REPEAT (사람 호출 정책은 원인 서명 기준 별도)
    assert [row["decision"] for row in document["alerts"]] == ["NEW", "REPEAT"]
    assert [row["first_onset"] for row in document["incidents"]] == [
        (T0 + STEP * 5).isoformat(),
        (T0 + STEP * 45).isoformat(),
    ]
    assert [row["action"] for row in document["decisions"]] == ["PAGE", "AUTO_CLOSE"]


def test_record_detection_is_idempotent_and_rejects_duplicate_subject(connection):
    monitoring = PostgresMonitoringRepository(connection)
    detect_and_work(connection, [0, 0, 0, 0, 0, 4, 4, 4], T0 + STEP * 7, [])
    rows = connection.execute("SELECT stage, action, reason FROM automation_decision").fetchall()
    assert rows == [("DETECT", "ALERT", "POOL_PENDING")]
    event_id = connection.execute("SELECT event_id FROM event").fetchone()[0]
    detection = monitoring.detections([event_id])[event_id]
    assert (detection.signal, detection.resource) == (Signal.POOL_PENDING, "usage-db")
    # 재감지(새 감시자 프로세스) = 같은 Event·감사 행, 알림 DUPLICATE
    watch = Watch(
        FakeMetrics({Signal.POOL_PENDING: [0, 0, 0, 0, 0, 4, 4, 4]}),
        monitoring,
        QueuedIngest(PostgresAlertRepository(connection), backlog_limit=None, clock=lambda: T0),
        ObservationRun("watch-it-2", T0, None),
        STEP,
        timedelta(minutes=5),
        Detector(SETTINGS),
        signals=[Signal.POOL_PENDING],
        clock=lambda: T0 + STEP * 7,
    )
    watch.tick()
    assert dict(watch.stats.outcomes) == {"DUPLICATE": 1}
    assert connection.execute("SELECT count(*) FROM event").fetchone()[0] == 1
    assert connection.execute("SELECT count(*) FROM automation_decision").fetchone()[0] == 1
