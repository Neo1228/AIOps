"""a7 Incident 단위 원인 후보 (P2-06): 근거 등급, 고유 trace 지지, 2차 증상·충돌·독립 사건 처리."""

from datetime import timedelta
from uuid import uuid4

from factories import T0

from incident_intelligence.correlation.domain.incident_root_cause import (
    CandidateSelection,
    incident_root_cause,
)
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    MetricSignalRef,
    RootCauseCandidate,
    SpanStep,
)

PROVIDER = RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
POOL_500 = RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "http_500")
POOL_TIMEOUT = RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "timeout")
JOB = RootCauseCandidate("agent-orchestrator", "CleanupJob.run", "latency")
CALLER = RootCauseCandidate("agent-orchestrator", "chat", "timeout")


def traced(candidate: RootCauseCandidate, trace: int, second: float = 0.0):
    evidence = EventEvidence(
        uuid4(),
        "r-1",
        EvidenceKind.TRACE,
        candidate,
        T0,
        1.0,
        trace_id=f"{trace:032x}",
        span_path=(SpanStep("aa00000000000001", candidate.service, "POST", 10.0, True),),
    )
    return T0 + timedelta(seconds=second), evidence


def metric(candidate: RootCauseCandidate, second: float = 0.0):
    signal = MetricSignalRef("CLIENT_TIMEOUT", candidate.service, "metrics/1.prom", "x_total", 1.0)
    evidence = EventEvidence(
        uuid4(), "r-1", EvidenceKind.METRIC, candidate, T0, 1.0, metric_signals=(signal,)
    )
    return T0 + timedelta(seconds=second), evidence


def test_support_counts_distinct_traces_not_events():
    chatty = [traced(PROVIDER, 1, second) for second in range(5)]  # trace 1개의 Event 5건
    spread = [traced(POOL_500, trace, 1.0) for trace in (2, 3)]

    root = incident_root_cause(chatty + spread)

    assert root.primary == POOL_500
    assert root.services["llm-provider"].support == 1
    assert root.services["usage-service"].support == 2


def test_error_evidence_outranks_latency_and_metric_candidates():
    jobs = [traced(JOB, trace) for trace in range(1, 6)]
    callers = [metric(CALLER, 1.0) for _ in range(5)]
    provider = [traced(PROVIDER, 9, 2.0)]

    root = incident_root_cause(jobs + callers + provider)

    assert root.primary == PROVIDER
    assert root.services["agent-orchestrator"].tier == 1  # 지표 오류 신호 > 지연


def test_same_service_error_types_keep_own_candidate():
    observations = [traced(POOL_500, 1), traced(POOL_500, 2), traced(POOL_TIMEOUT, 3, 5.0)]

    root = incident_root_cause(observations)

    assert root.primary == POOL_500
    assert root.resolve(observations[2][1]) == (POOL_TIMEOUT, CandidateSelection.PRIMARY)


def test_other_service_candidate_is_secondary_independent_or_conflict():
    pools = [traced(POOL_500, trace, 1.0) for trace in range(1, 5)]
    late = traced(PROVIDER, 9, 30.0)
    residual = traced(JOB, 10, 0.0)

    root = incident_root_cause([*pools, late, residual])

    assert root.resolve(late[1]) == (POOL_500, CandidateSelection.SECONDARY_SYMPTOM)
    assert root.resolve(residual[1]) == (JOB, CandidateSelection.INDEPENDENT)
    contested = incident_root_cause([*pools, *(traced(PROVIDER, trace, 30.0) for trace in (11, 12))])
    assert contested.resolve(late[1]) == (None, CandidateSelection.CONFLICT)  # 지지 2 ≥ 4 × 0.5


def test_run_without_candidates_has_no_primary():
    root = incident_root_cause([])

    assert root.primary is None
    assert root.resolve(None) == (None, None)
