"""V0012: 장애 상관 결정(CORRELATE·REMEDIATE) + 조치·전이 감사 기록, 감지 → 장애 → 승인 → 실행 → 확인 (P8-01·P8-02)."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from otlp_fixtures import pool_timeout_trace
from test_monitoring import SETTINGS, STEP, T0, FakeMetrics, FixedTraces, spans_of
from test_remediation import CATALOG, FakeProbe, FakeRunner

from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.alert_processing.application.work_queue import AlertWorker, WorkOutcome
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.live_evidence import LiveEvidence
from incident_intelligence.monitoring.application.triage_incidents import TriageIncidents
from incident_intelligence.monitoring.application.watch import Watch
from incident_intelligence.monitoring.domain.detection import Detector, Signal
from incident_intelligence.monitoring.domain.triage import Action, AutomationDecision, Reason, Stage
from incident_intelligence.remediation.adapters.postgres_remediation_repository import (
    PostgresRemediationRepository,
)
from incident_intelligence.remediation.application.decide_approval import decide_approval
from incident_intelligence.remediation.application.run_remediation import RunRemediation
from incident_intelligence.remediation.domain.remediation import State
from incident_intelligence.remediation.domain.runbook import Level

pytestmark = pytest.mark.integration

LONG = timedelta(days=3650)


def detect_and_work(connection, offset: int) -> None:
    values = [0.0] * offset + [0, 0, 0, 0, 0, 4, 4, 4]
    alerts = PostgresAlertRepository(connection)
    watch = Watch(
        FakeMetrics({Signal.POOL_PENDING: values, Signal.POOL_TIMEOUT: values}),
        PostgresMonitoringRepository(connection),
        QueuedIngest(alerts, backlog_limit=None, clock=lambda: T0),
        ObservationRun(f"watch-p8-{offset}", T0, None),
        STEP,
        timedelta(minutes=30),
        Detector(SETTINGS),
        signals=[Signal.POOL_PENDING, Signal.POOL_TIMEOUT],
        clock=lambda: T0 + STEP * (offset + 7),
    )
    assert len(watch.tick()) == 2
    traces = [spans_of(pool_timeout_trace("e" * 32, T0, "ee"))]
    monitoring = PostgresMonitoringRepository(connection)
    worker = AlertWorker(alerts, AnalyzeGroup(alerts, LiveEvidence(monitoring, FixedTraces(traces))), "w1")
    while worker.run_once() is not WorkOutcome.IDLE:
        pass


def test_fault_handoff_approval_execution_and_audit(connection):
    monitoring = PostgresMonitoringRepository(connection)
    repository = PostgresRemediationRepository(connection, horizon=LONG)
    runner, probe = (
        FakeRunner(),
        FakeProbe({"POOL_PENDING": {"usage-service": 0.0}, "POOL_TIMEOUT": {"usage-service": 0.0}}),
    )
    notices = []
    loop = RunRemediation(repository, CATALOG, runner, probe, lambda r, t: notices.append(t))
    triage = TriageIncidents(monitoring, lambda d: None, remediate=True)

    detect_and_work(connection, 0)
    decisions = triage.run()
    assert [(d.action, d.reason) for d in decisions] == [(Action.REMEDIATE, Reason.NEW_SIGNATURE.value)]
    assert decisions[0].signature == "usage-service POST /v1/quota-reservations"
    loop.run()
    (item,) = repository.listing()
    assert (item.state, item.level, item.runbook) == (State.AWAITING_APPROVAL, Level.L2, "drain-connections")
    assert {(t.signal, t.service) for t in item.targets} == {
        ("POOL_PENDING", "usage-service"),
        ("POOL_TIMEOUT", "usage-service"),
    }
    decide_approval(repository, item.remediation_id, True, "operator", datetime.now(UTC))
    loop.run()
    loop.run()
    assert repository.get(item.remediation_id).state is State.VERIFIED
    assert loop.run() == [] and runner.calls == ["DELETE svc/ops/drain"]

    # 같은 서명 반복 (다른 시간대) → L3 자율 조치, 사람 개입 0
    detect_and_work(connection, 40)
    assert [(d.action, d.reason) for d in triage.run()] == [(Action.REMEDIATE, Reason.REPEAT_SIGNATURE.value)]
    loop.run()
    loop.run()
    second = [r for r in repository.listing() if r.remediation_id != item.remediation_id]
    assert [(r.level, r.state) for r in second] == [(Level.L3, State.VERIFIED)]
    assert [t.requests_approval for t in notices] == [True]

    document = repository.export()
    reasons = [
        (row["from_state"], row["to_state"], row["reason"], row["actor"]) for row in document["transitions"]
    ]
    assert ("AWAITING_APPROVAL", "EXECUTING", "APPROVED", "operator") in reasons
    assert sum(1 for row in reasons if row[2] == "ACTION_EXECUTED") == 2
    assert [row["state"] for row in document["remediations"]] == ["VERIFIED", "VERIFIED"]


def test_correlate_decision_constraints(connection):
    detect_and_work(connection, 0)
    incident_id = connection.execute("SELECT incident_id FROM alert_incident").fetchone()[0]
    monitoring = PostgresMonitoringRepository(connection)
    decision = AutomationDecision(
        Stage.TRIAGE,
        "deferred:g",
        Action.CORRELATE,
        Reason.SAME_FAULT.value,
        "triage",
        T0,
        correlated_to=incident_id,
    )
    assert monitoring.add_decision(decision)
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO automation_decision (stage, subject, action, reason, actor, decided_at)"
            " VALUES ('TRIAGE', 'x', 'CORRELATE', 'SAME_FAULT', 'triage', now())"
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO remediation (remediation_id, incident_id, level, confidence, novelty, state, proposed_at)"
            " VALUES (gen_random_uuid(), %s, 3, 'STRONG', 'REPEAT', 'EXECUTING', now())",
            (incident_id,),
        )
