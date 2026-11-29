"""알림 처리 (P5-01~P5-04): 그룹 키, 그룹 a7 판정, E1 동기 분석, E2 멱등 수신·Backpressure·그룹당 분석 1회·
후속 알림 반영·재시도·DLQ·lease 상실 롤백·장애 주입."""

from datetime import timedelta

import pytest
from factories import T0, TickingClock, make_event
from in_memory_alert_processing import InMemoryAlertRepository
from in_memory_evidence import InMemoryEvidenceRepository

from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.fault_injection import (
    KILL_EXIT_CODE,
    WorkerFaultInjector,
    WorkerFaultProfile,
)
from incident_intelligence.alert_processing.application.ingest_alerts import (
    BacklogGauge,
    QueuedIngest,
    SyncIngest,
)
from incident_intelligence.alert_processing.application.ports import LeaseLostError
from incident_intelligence.alert_processing.application.work_queue import (
    AlertWorker,
    WorkOutcome,
    retry_delay,
)
from incident_intelligence.alert_processing.domain.alert import (
    Alert,
    AnalysisKind,
    IngestOutcome,
    JobStatus,
    group_key,
)
from incident_intelligence.alert_processing.domain.group_judgment import GroupMember, judge_group
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    RootCauseCandidate,
    SpanStep,
)
from incident_intelligence.ingestion.domain.event import ErrorCategory

PROVIDER = RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
WINDOW = timedelta(minutes=5)


def alert(number: int, second: float = 0.0, message: str | None = None, **event) -> Alert:
    text = message or f"assistant_message_outcome_unknown duration_ms={2000 + number}"
    source = f"logs/chat-api.log:{number}"
    return Alert(
        f"r-1/{source}",
        make_event(source=source, message=text, observed_at=T0 + timedelta(seconds=second), **event),
    )


def traced(item: Alert, candidate: RootCauseCandidate = PROVIDER, trace: int = 1) -> EventEvidence:
    return EventEvidence(
        item.event.event_id,
        item.event.run_id,
        EvidenceKind.TRACE,
        candidate,
        T0,
        1.0,
        trace_id=f"{trace:032x}",
        span_path=(SpanStep("aa00000000000001", candidate.service, "POST", 10.0, True),),
    )


@pytest.fixture
def setup():
    repository = InMemoryAlertRepository()
    evidence = InMemoryEvidenceRepository()
    clock = TickingClock(T0 + timedelta(hours=1), timedelta(milliseconds=10))
    return repository, evidence, clock


def worker_for(repository, evidence, clock, owner="w1", before_commit=None, max_attempts=3) -> AlertWorker:
    analyze = AnalyzeGroup(repository, evidence, clock=clock, before_commit=before_commit)
    return AlertWorker(repository, analyze, owner, max_attempts=max_attempts, clock=clock)


def drain(worker: AlertWorker, limit: int = 50) -> list[WorkOutcome]:
    outcomes = []
    for _ in range(limit):
        outcome = worker.run_once()
        if outcome is WorkOutcome.IDLE:
            return outcomes
        outcomes.append(outcome)
    raise AssertionError("배수 미완료")


def evidence_for(evidence: InMemoryEvidenceRepository, *alerts: Alert) -> None:
    for item in alerts:
        evidence.evidences[item.event.event_id] = traced(item)


# --- 그룹 키·그룹 판정 ---


def test_group_key_joins_variable_values_in_same_window_and_splits_windows_and_messages():
    first, second = alert(1, 10.0), alert(2, 200.0)
    later = alert(3, 400.0)
    other = alert(4, 10.0, message="quota reservation failed")
    assert group_key(first, WINDOW) == group_key(second, WINDOW)
    assert group_key(first, WINDOW) != group_key(later, WINDOW)
    assert group_key(first, WINDOW) != group_key(other, WINDOW)
    assert group_key(first, WINDOW).endswith("@2026-11-27T12:00:00+00:00")


def test_judge_group_applies_a7_rule_policy_and_deferral():
    traced_alert, missing, rejected = (
        alert(1),
        alert(2, 1.0),
        alert(3, 2.0, category=ErrorCategory.POLICY_REJECTION),
    )
    evidences = {traced_alert.event.event_id: traced(traced_alert)}
    verdict = judge_group(
        [GroupMember(item.alert_key, item.event) for item in (rejected, missing, traced_alert)], evidences
    )
    by_key = {member.alert_key: member for member in verdict.members}
    assert verdict.primary == PROVIDER
    assert by_key[traced_alert.alert_key].links_incident
    assert by_key[traced_alert.alert_key].fingerprint.endswith(f"root_cause={PROVIDER.key}")
    assert by_key[missing.alert_key].candidate is None and not by_key[missing.alert_key].links_incident
    assert by_key[rejected.alert_key].ignored
    assert [member.alert_key for member in verdict.members] == [
        traced_alert.alert_key,
        missing.alert_key,
        rejected.alert_key,
    ]


# --- E2 수신 ---


def test_queued_ingest_ignores_duplicate_key_and_rejects_over_backlog_limit(setup):
    repository, _, clock = setup
    ingest = QueuedIngest(
        repository, backlog_limit=2, gauge=BacklogGauge(ttl_seconds=0), window=WINDOW, clock=clock
    )
    first, second, third = alert(1), alert(2), alert(3)
    assert ingest.ingest(first) is IngestOutcome.ACCEPTED
    assert ingest.ingest(first) is IngestOutcome.DUPLICATE
    assert ingest.ingest(second) is IngestOutcome.ACCEPTED
    assert ingest.ingest(third) is IngestOutcome.REJECTED
    assert len(repository.alerts) == 2
    (job,) = repository.jobs.values()
    assert job.job.alert_count == 2


# --- E2 Worker ---


def test_worker_analyzes_group_once_and_attaches_late_alert_without_full_reanalysis(setup):
    repository, evidence, clock = setup
    ingest = QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock)
    early = [alert(number, number) for number in range(1, 4)]
    late = alert(9, 9.0)
    evidence_for(evidence, *early, late)
    for item in early:
        ingest.ingest(item)
    worker = worker_for(repository, evidence, clock)
    assert drain(worker) == [WorkOutcome.DONE]
    ingest.ingest(late)
    assert drain(worker) == [WorkOutcome.DONE]
    kinds = [analysis.kind for analysis in repository.analyses]
    assert kinds == [AnalysisKind.FULL, AnalysisKind.ATTACH]
    decisions = [repository.judgments[item.alert_key].decision for item in (*early, late)]
    assert decisions == [Decision.NEW, Decision.ATTACHED, Decision.ATTACHED, Decision.ATTACHED]
    assert len({judgment.incident_id for judgment in repository.judgments.values()}) == 1
    (job,) = repository.jobs.values()
    assert job.job.status is JobStatus.DONE and job.job.judged_count == 4


def test_alert_arriving_during_analysis_reopens_job(setup):
    repository, evidence, clock = setup
    ingest = QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock)
    first, during = alert(1), alert(2, 1.0)
    evidence_for(evidence, first, during)
    ingest.ingest(first)

    def arrive(_analysis):
        if during.alert_key not in repository.alerts:
            ingest.ingest(during)

    worker = worker_for(repository, evidence, clock, before_commit=arrive)
    assert drain(worker) == [WorkOutcome.DONE, WorkOutcome.DONE]
    assert set(repository.judgments) == {first.alert_key, during.alert_key}


def test_failed_attempts_roll_back_retry_then_dead_letter_and_reprocess(setup):
    repository, evidence, clock = setup
    ingest = QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock)
    item = alert(1)
    evidence_for(evidence, item)
    ingest.ingest(item)

    def broken(_analysis):
        raise RuntimeError("db write failed")

    worker = worker_for(repository, evidence, clock, before_commit=broken, max_attempts=2)
    first = worker.run_once()
    assert first is WorkOutcome.RETRY
    assert repository.analyses == [] and repository.judgments == {}
    clock.now += retry_delay(1)
    assert worker.run_once() is WorkOutcome.DEAD
    (job,) = repository.jobs.values()
    assert job.job.status is JobStatus.DEAD
    assert [(key, attempt) for key, attempt, _, _ in repository.dead_letters] == [(job.job.group_key, 2)]
    assert repository.backlog() == 0

    assert repository.reprocess_dead_letters(clock()) == [job.job.group_key]
    assert drain(worker_for(repository, evidence, clock)) == [WorkOutcome.DONE]
    assert list(repository.judgments) == [item.alert_key]


def test_expired_lease_is_recovered_and_stale_owner_rolls_back(setup):
    repository, evidence, clock = setup
    ingest = QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock)
    item = alert(1)
    evidence_for(evidence, item)
    ingest.ingest(item)
    stale = repository.claim("dead-worker", clock(), timedelta(seconds=5))
    assert stale is not None and stale.attempt == 1
    clock.now += timedelta(seconds=6)
    recovered = repository.claim("w2", clock(), timedelta(seconds=5))
    assert recovered is not None and recovered.recovered and recovered.attempt == 2

    analyze = AnalyzeGroup(repository, evidence, clock=clock)
    with pytest.raises(LeaseLostError):
        analyze.queued(stale.group_key, "dead-worker", 1)
    assert repository.analyses == [] and repository.judgments == {}
    analyze.queued(recovered.group_key, "w2", recovered.attempt)
    assert list(repository.judgments) == [item.alert_key]


def test_lease_expiry_beyond_max_attempts_goes_to_dead_letter(setup):
    repository, evidence, clock = setup
    QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock).ingest(alert(1))
    for owner in ("a", "b"):
        assert repository.claim(owner, clock(), timedelta(seconds=1)) is not None
        clock.now += timedelta(seconds=2)
    assert worker_for(repository, evidence, clock, max_attempts=2).run_once() is WorkOutcome.DEAD
    assert len(repository.dead_letters) == 1


def test_kill_fault_exits_before_commit_and_write_fault_is_deterministic(setup):
    repository, evidence, clock = setup
    exits: list[int] = []
    failures: list[str] = []
    profile = WorkerFaultProfile(kill_on_analysis=1, write_failure_rate=1.0, seed=7)
    injector = WorkerFaultInjector(profile, lambda: failures.append("fail"), exit_process=exits.append)
    QueuedIngest(repository, None, window=WINDOW, group_wait=timedelta(0), clock=clock).ingest(alert(1))
    evidence_for(evidence, *[stored.alert for stored in repository.alerts.values()])
    worker_for(repository, evidence, clock, before_commit=injector).run_once()
    assert exits == [KILL_EXIT_CODE] and failures == ["fail"]
    never = WorkerFaultInjector(WorkerFaultProfile(write_failure_rate=0.0), lambda: failures.append("x"))
    assert never.write_failures == 0


# --- E1 동기 분석 ---


def test_sync_ingest_analyzes_every_delivery_and_keeps_single_judgment(setup):
    repository, evidence, clock = setup
    first, second = alert(1), alert(2, 1.0)
    evidence_for(evidence, first, second)
    ingest = SyncIngest(
        repository, AnalyzeGroup(repository, evidence, clock=clock), window=WINDOW, clock=clock
    )
    for item in (first, second, first):
        assert ingest.ingest(item) is IngestOutcome.ACCEPTED
    assert len(repository.analyses) == 3
    assert [analysis.trigger_alert_key for analysis in repository.analyses] == [
        first.alert_key,
        second.alert_key,
        first.alert_key,
    ]
    assert set(repository.judgments) == {first.alert_key, second.alert_key}
    assert repository.judgments[second.alert_key].decision is Decision.ATTACHED
    assert len(repository.incidents) == 1
