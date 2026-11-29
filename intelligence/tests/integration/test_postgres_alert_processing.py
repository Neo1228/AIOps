"""V0009 알림 큐 (P5-03·P5-04): 멱등 수신, 그룹 작업 UPSERT, `FOR UPDATE SKIP LOCKED` 동시 획득, lease 만료 복구,
DB 저장 실패 롤백·재시도(중복 행 0), DLQ·재처리, E2 그룹 전체 분석 1건 제약."""

import threading
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from factories import ingest_fixture_runs

from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.fault_injection import (
    WorkerFaultInjector,
    WorkerFaultProfile,
)
from incident_intelligence.alert_processing.application.ingest_alerts import BacklogGauge, QueuedIngest
from incident_intelligence.alert_processing.application.ports import LeaseLostError
from incident_intelligence.alert_processing.application.work_queue import AlertWorker, WorkOutcome
from incident_intelligence.alert_processing.domain.alert import Alert, IngestOutcome, JobStatus, group_key
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.persistence.database import connect

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
LEASE = timedelta(seconds=5)


def _alerts(connection) -> list[Alert]:
    events = PostgresEventRepository(connection)
    ingest_fixture_runs(events)
    return [
        Alert(f"{event.run_id}/{event.source}", event, NOW) for event in events.list_events("r-fixture-b")
    ]


def _ingest(repository, alerts, limit=None) -> list[IngestOutcome]:
    ingest = QueuedIngest(
        repository, limit, gauge=BacklogGauge(ttl_seconds=0), group_wait=timedelta(0), clock=lambda: NOW
    )
    return [ingest.ingest(alert) for alert in alerts]


def _count(connection, table: str) -> int:
    return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_enqueue_is_idempotent_and_groups_by_key(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    outcomes = _ingest(repository, [*alerts, alerts[0], alerts[1]])
    assert outcomes.count(IngestOutcome.DUPLICATE) == 2
    assert _count(connection, "alert") == len(alerts)
    groups = {group_key(alert) for alert in alerts}
    rows = connection.execute("SELECT group_key, alert_count, status FROM alert_group_job").fetchall()
    assert {row[0] for row in rows} == groups
    assert sum(row[1] for row in rows) == len(alerts)
    assert repository.backlog() == len(alerts)


def test_backpressure_rejects_when_backlog_reaches_limit(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    outcomes = _ingest(repository, alerts, limit=2)
    assert outcomes[:2] == [IngestOutcome.ACCEPTED, IngestOutcome.ACCEPTED]
    assert set(outcomes[2:]) == {IngestOutcome.REJECTED}
    assert _count(connection, "alert") == 2


def test_skip_locked_claims_each_job_once_under_concurrency(connection, schema):
    for number in range(40):
        connection.execute(
            "INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at) "
            "VALUES (%s, 'PENDING', 1, %s, %s, %s)",
            (f"g{number:02d}", NOW, NOW, NOW),
        )
    claimed: list[str] = []
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def claim_all(owner: str) -> None:
        with connect(schema=schema) as own:
            repository = PostgresAlertRepository(own)
            barrier.wait()
            while (job := repository.claim(owner, NOW, LEASE)) is not None:
                with lock:
                    claimed.append(job.group_key)

    threads = [threading.Thread(target=claim_all, args=(f"w{n}",)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(claimed) == [f"g{number:02d}" for number in range(40)]
    owners = connection.execute("SELECT count(DISTINCT lease_owner) FROM alert_group_job").fetchone()[0]
    assert owners > 1


def test_expired_lease_recovery_without_duplicate_analysis(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    _ingest(repository, alerts)
    evidence = PostgresEvidenceRepository(connection)
    stale = repository.claim("killed", NOW, LEASE)
    assert stale is not None
    later = NOW + LEASE + timedelta(seconds=1)
    jobs = []
    while (job := repository.claim("w2", later, LEASE)) is not None:
        jobs.append(job)
    recovered = next(job for job in jobs if job.group_key == stale.group_key)
    assert recovered.recovered and recovered.attempt == 2

    with pytest.raises(LeaseLostError):
        AnalyzeGroup(repository, evidence, clock=lambda: NOW).queued(stale.group_key, "killed", 1)
    assert _count(connection, "alert_analysis") == 0 and _count(connection, "alert_judgment") == 0

    analyze = AnalyzeGroup(repository, evidence, clock=lambda: later)
    for job in jobs:
        analyze.queued(job.group_key, "w2", job.attempt)
    assert _count(connection, "alert_judgment") == len(alerts)
    full = connection.execute(
        "SELECT group_key, count(*) FROM alert_analysis WHERE kind = 'FULL' GROUP BY 1 HAVING count(*) > 1"
    ).fetchall()
    assert full == []
    statuses = connection.execute("SELECT DISTINCT status FROM alert_group_job").fetchall()
    assert statuses == [(JobStatus.DONE.value,)]


def test_db_write_failure_rolls_back_and_retry_writes_once(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    _ingest(repository, alerts[:1])
    ticks = iter(NOW + timedelta(milliseconds=300 * step) for step in range(100))

    def clock():
        return next(ticks)

    injector = WorkerFaultInjector(WorkerFaultProfile(write_failure_rate=1.0), repository.fail_write)
    failing = AlertWorker(
        repository,
        AnalyzeGroup(repository, PostgresEvidenceRepository(connection), clock=clock, before_commit=injector),
        "w1",
        clock=clock,
    )
    assert failing.run_once() is WorkOutcome.RETRY
    assert injector.write_failures == 1
    assert _count(connection, "alert_analysis") == 0 and _count(connection, "alert_judgment") == 0
    error = connection.execute("SELECT last_error FROM alert_group_job").fetchone()[0]
    assert "QueryCanceled" in error

    healthy = AlertWorker(
        repository,
        AnalyzeGroup(repository, PostgresEvidenceRepository(connection), clock=clock),
        "w2",
        clock=clock,
    )
    assert healthy.run_once() is WorkOutcome.DONE
    assert _count(connection, "alert_judgment") == 1 and _count(connection, "alert_analysis") == 1


def test_dead_letter_after_max_attempts_and_reprocess(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    _ingest(repository, alerts[:1])
    job = repository.claim("w1", NOW, LEASE)
    assert job is not None
    assert repository.fail(job.group_key, "w1", "boom", NOW, None)
    assert repository.fail(job.group_key, "w1", "boom", NOW, None) is False
    assert connection.execute("SELECT status FROM alert_group_job").fetchone()[0] == "DEAD"
    assert connection.execute("SELECT group_key, attempt FROM alert_dead_letter").fetchall() == [
        (job.group_key, 1)
    ]
    assert repository.backlog() == 0
    assert repository.reprocess_dead_letters(NOW) == [job.group_key]
    assert repository.reprocess_dead_letters(NOW) == []
    row = connection.execute("SELECT status, attempt FROM alert_group_job").fetchone()
    assert row == ("PENDING", 0)


def test_alert_received_during_analysis_reopens_job(connection, schema):
    repository = PostgresAlertRepository(connection)
    first, *rest = [alert for alert in _alerts(connection)]
    second = next(alert for alert in rest if group_key(alert) == group_key(first))
    _ingest(repository, [first])
    job = repository.claim("w1", NOW, LEASE)
    assert job is not None
    with connect(schema=schema) as other:
        _ingest(PostgresAlertRepository(other), [second])
    assert repository.complete_job(job.group_key, "w1", 1, NOW)
    assert connection.execute("SELECT status, alert_count, judged_count FROM alert_group_job").fetchone() == (
        "PENDING",
        2,
        1,
    )


def test_queue_full_analysis_unique_per_group(connection):
    repository = PostgresAlertRepository(connection)
    alerts = _alerts(connection)
    _ingest(repository, alerts[:1])
    key = group_key(alerts[0])
    insert = (
        "INSERT INTO alert_analysis (analysis_id, group_key, mode, kind, attempt, member_count, judged_count, "
        "processing_ms, started_at, finished_at) VALUES (gen_random_uuid(), %s, %s, 'FULL', 1, 1, 1, 0, %s, %s)"
    )
    connection.execute(insert, (key, "QUEUE", NOW, NOW))
    connection.execute(insert, (key, "SYNC", NOW, NOW))
    with pytest.raises(psycopg.errors.UniqueViolation):
        connection.execute(insert, (key, "QUEUE", NOW, NOW))
