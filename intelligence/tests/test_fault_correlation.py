"""장애 상관 (P8-01): 같은 장애 Incident 묶기, 원인 서명(오류 유형 제외), 지연 근거 한정."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from incident_intelligence.evidence.domain.trace import Span
from incident_intelligence.monitoring.domain.detection import SignalFamily
from incident_intelligence.monitoring.domain.fault_correlation import (
    AlertRef,
    CorrelationSettings,
    Fault,
    FaultMember,
    Placement,
    TriageRecord,
    assemble,
    choose_primary,
    correlate,
    ranked_signatures,
    signature_of,
)
from incident_intelligence.monitoring.domain.window_evidence import window_finding

T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
USAGE_TIMEOUT = "usage-service POST /v1/quota-reservations timeout"
USAGE_500 = "usage-service POST /v1/quota-reservations http_500"
PROVIDER_LATENCY = "llm-provider POST /v1/chat/completions latency"


def incident(
    root_cause: str,
    signal: str,
    service: str,
    onset_seconds: float,
    path: tuple[str, ...] = ("chat-api", "agent-orchestrator", "usage-service"),
    detected_seconds: float | None = None,
    alerts: int = 1,
) -> FaultMember:
    onset = T0 + timedelta(seconds=onset_seconds)
    incident_id = uuid4()
    refs = tuple(
        AlertRef(f"{signal}:{service}@{onset_seconds}#{i}", signal, service, onset, 1.0, root_cause)
        for i in range(alerts)
    )
    detected = T0 + timedelta(seconds=onset_seconds + 20 if detected_seconds is None else detected_seconds)
    return FaultMember(
        subject=f"incident:{incident_id}",
        group_key=f"{signal}:{service}",
        detected_at=detected,
        alerts=refs,
        incident_id=incident_id,
        root_cause=root_cause,
        path_services=frozenset(path),
    )


def deferred(signal: str, service: str, onset_seconds: float) -> FaultMember:
    onset = T0 + timedelta(seconds=onset_seconds)
    return FaultMember(
        subject=f"deferred:{signal}:{service}",
        group_key=f"{signal}:{service}",
        detected_at=onset + timedelta(seconds=20),
        alerts=(AlertRef(f"{signal}:{service}@{onset_seconds}", signal, service, onset, 1.0, None),),
    )


NOW = T0 + timedelta(hours=1)


def placements(assignments) -> list[tuple[Placement, str | None]]:
    return [(a.placement, a.primary.subject if a.primary else None) for a in assignments]


def test_signature_ignores_error_type():
    assert (
        signature_of(USAGE_TIMEOUT) == signature_of(USAGE_500) == "usage-service POST /v1/quota-reservations"
    )
    assert signature_of(None) is None and signature_of("broken") is None


def test_same_fault_incidents_become_one_fault_with_error_evidence_primary():
    # EXP-0013 형태: 같은 서비스·연산 timeout·http_500 + 해제 직후 LLM 지연 (2차 증상)
    timeout = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 0, alerts=3)
    error = incident(USAGE_500, "ERROR_RATIO", "agent-orchestrator", 0, alerts=2)
    pool = incident(USAGE_TIMEOUT, "POOL_PENDING", "usage-service", 0)
    latency = incident(
        PROVIDER_LATENCY,
        "LATENCY_P95",
        "llm-gateway",
        30,
        path=("chat-api", "agent-orchestrator", "llm-gateway", "llm-provider"),
    )
    assignments = correlate([latency, error, timeout, pool], [], NOW)
    primaries = [a.member for a in assignments if a.placement is Placement.PRIMARY]
    assert len(primaries) == 1
    assert primaries[0].signature == "usage-service POST /v1/quota-reservations"
    assert {a.member.subject for a in assignments} == {m.subject for m in (latency, error, timeout, pool)}
    assert all(a.primary is primaries[0] for a in assignments if a.placement is Placement.CORRELATE)


def test_primary_prefers_error_evidence_over_latency_only():
    latency = incident(
        PROVIDER_LATENCY, "LATENCY_P95", "llm-gateway", 0, alerts=3, path=("chat-api", "llm-gateway")
    )
    error = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 5, alerts=1)
    assert choose_primary([latency, error]) is error


def test_ranked_signatures_orders_by_evidence_and_first_item_is_primary_signature():
    latency = incident(PROVIDER_LATENCY, "LATENCY_P95", "llm-gateway", 0, alerts=3)
    error = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 5)
    pool = incident(USAGE_TIMEOUT.replace("usage-service", "db-client"), "POOL_PENDING", "db-client", 9)
    ranking = ranked_signatures([latency, error, pool])
    assert ranking == [
        "db-client POST /v1/quota-reservations",
        "usage-service POST /v1/quota-reservations",
        "llm-provider POST /v1/chat/completions",
    ]
    assert choose_primary([latency, error, pool]).signature == ranking[0]


def test_ranked_signatures_is_empty_without_candidates():
    assert ranked_signatures([deferred("TIMEOUT", "chat-api", 0)]) == []
    with pytest.raises(ValueError):
        choose_primary([deferred("TIMEOUT", "chat-api", 0)])


def test_disjoint_time_or_path_stays_separate():
    first = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 0)
    later = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 600)  # 같은 원인, window 밖 = 새 장애
    unrelated = incident(
        "tool-runtime POST /v1/tools error", "ERROR_RATIO", "tool-runtime", 10, path=("tool-runtime",)
    )
    assignments = correlate([first, later, unrelated], [], NOW)
    assert [a.placement for a in assignments] == [Placement.PRIMARY] * 3


def test_pending_member_joins_existing_fault_and_deferred_joins_by_time():
    primary = incident(USAGE_TIMEOUT, "POOL_PENDING", "usage-service", 0)
    fault = Fault(primary, (primary,), "REMEDIATE", "NEW_SIGNATURE")
    follow = incident(USAGE_500, "ERROR_RATIO", "chat-api", 40)
    unknown = deferred("LATENCY_P95", "llm-gateway", 70)  # 원인 미상, 장애 최근 onset + 60초 안
    late = deferred("LATENCY_P95", "llm-gateway", 200)  # window 밖 → 판단 보류 호출
    assignments = correlate([follow, unknown, late], [fault], NOW)
    assert placements(assignments) == [
        (Placement.CORRELATE, primary.subject),
        (Placement.CORRELATE, primary.subject),
        (Placement.DEFERRED, None),
    ]


def test_settle_holds_new_fault_and_overlapping_deferred():
    fresh = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 0, detected_seconds=25)
    waiting = deferred("LATENCY_P95", "llm-gateway", 10)
    settings = CorrelationSettings(settle=timedelta(seconds=10))
    assert correlate([fresh, waiting], [], T0 + timedelta(seconds=30), settings) == []
    later = correlate([fresh, waiting], [], T0 + timedelta(seconds=40), settings)
    assert [a.placement for a in later] == [Placement.PRIMARY, Placement.CORRELATE]


def test_assemble_rebuilds_faults_from_decisions():
    primary = incident(USAGE_TIMEOUT, "TIMEOUT", "chat-api", 0)
    member = incident(USAGE_500, "ERROR_RATIO", "chat-api", 5)
    pending = incident(USAGE_500, "ERROR_RATIO", "agent-orchestrator", 8)
    records = [
        TriageRecord(primary.subject, "REMEDIATE", "NEW_SIGNATURE", primary.incident_id),
        TriageRecord(member.subject, "CORRELATE", "SAME_FAULT", member.incident_id, primary.incident_id),
    ]
    left, faults = assemble([primary, member, pending], records)
    assert left == (pending,)
    assert len(faults) == 1 and faults[0].members == (primary, member)
    assert faults[0].action == "REMEDIATE" and len(faults[0].alerts) == 2


def _span(span_id: str, parent: str | None, service: str, seconds: float, peer: str | None = None) -> Span:
    start = int(T0.timestamp() * 1e9)
    return Span(
        "t" + span_id[0],
        span_id,
        parent,
        service,
        "op",
        3 if peer else 2,
        start,
        start + int(seconds * 1e9),
        0,
        "",
        {"server.address": peer} if peer else {},
    )


def test_latency_evidence_limited_to_slow_spans_of_anomalous_service():
    # 진입 지연 최상위 trace = 사용량 대기(5초) + 정상 LLM 호출(0.5초) → 지연 상위 규칙은 이 trace 선택
    waits = [
        _span("a1", None, "chat-api", 5.6),
        _span("a2", "a1", "chat-api", 5.0, peer="usage-service"),
        _span("a3", "a1", "chat-api", 0.5, peer="llm-gateway"),
    ]
    slow_llm = [_span("b1", None, "chat-api", 3.2), _span("b2", "b1", "chat-api", 3.0, peer="llm-gateway")]
    traces = [waits, slow_llm] + [[_span(f"c{i}", None, "chat-api", 0.1)] for i in range(8)]
    legacy = window_finding(SignalFamily.LATENCY, "llm-gateway", traces)
    limited = window_finding(SignalFamily.LATENCY, "llm-gateway", traces, latency_threshold=1.0)
    assert legacy is not None and legacy.finding.candidate.service == "usage-service"
    assert limited is not None and limited.finding.candidate.service == "llm-gateway"
    assert limited.abnormal_traces == 1
    assert window_finding(SignalFamily.LATENCY, "llm-gateway", traces, latency_threshold=4.0) is None


def test_member_requires_alerts():
    with pytest.raises(ValueError):
        FaultMember("incident:x", "g", T0, (), UUID(int=1))


CALLER = "agent-orchestrator invoke_agent timeout"


def test_saturation_support_outranks_more_caller_errors():
    # EXP-0014 1차 시험 형태: 호출 측 오류 근거 5건(피호출 span 미완료) vs 포화 신호 근거 2건
    caller = incident(CALLER, "TIMEOUT", "chat-api", 0, alerts=5, path=("chat-api", "agent-orchestrator"))
    pending = incident(USAGE_TIMEOUT, "POOL_PENDING", "usage-service", 30)
    timeouts = incident(USAGE_500, "POOL_TIMEOUT", "usage-service", 60)
    assert choose_primary([caller, pending, timeouts]) is pending
    fault = Fault(caller, (caller, pending, timeouts), "REMEDIATE", "NEW_SIGNATURE")
    assert fault.lead is pending  # 결정 후 도착한 강한 근거 → 조치 계획 기준 재선정


def test_remediation_activity_extends_fault_window():
    primary = incident(USAGE_TIMEOUT, "POOL_PENDING", "usage-service", 0)
    burst = incident(
        PROVIDER_LATENCY,
        "LATENCY_P95",
        "llm-gateway",
        150,
        path=("chat-api", "agent-orchestrator", "llm-gateway"),
    )
    idle = Fault(primary, (primary,), "REMEDIATE", "NEW_SIGNATURE")
    assert [a.placement for a in correlate([burst], [idle], NOW)] == [Placement.PRIMARY]
    active = Fault(
        primary, (primary,), "REMEDIATE", "NEW_SIGNATURE", active_until=T0 + timedelta(seconds=120)
    )
    assert [a.placement for a in correlate([burst], [active], NOW)] == [Placement.CORRELATE]
