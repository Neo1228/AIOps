"""대표 원인 안정성 (EXP-0095): 기록된 실제 알림으로 만든 회귀 시험 + 규칙 경계.

입력 = `tests/fixtures/recorded_alerts/*.json`: 실험 실행 중 저장된 감지 알림·Incident·조치 종료 시각 (정답 정보 없음).
추출: `experiments/tools/lead_replay.py --fixture-run`. 근거 trace 경로 서비스는 내보내기에 없어 모든 Incident 구성원에 진입 서비스를 둠.

| 사례 | 기록 | 기대 |
| --- | --- | --- |
| closed_fault_absorbs_next | 자기 해소로 닫힌 장애(지연 잔여) 직후 다른 장애의 포화·오류 알림이 닫힌 장애에 합쳐져 미조치 | 새 장애, 대표 = 포화 서명 |
| residual_latency_precedes | 장애 직전 지연 잔여 알림 2건이 먼저 도착 | 포화 알림 도착까지 조치 계획 보류, 대표 = 포화 서명 |
| residual_latency_second_occurrence | 같은 원인의 두 번째 발생 직전 지연 잔여 (EXP-0016 오분류 형태) | 위와 동일 |
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from incident_intelligence.monitoring.domain.fault_correlation import (
    AlertRef,
    CorrelationSettings,
    Fault,
    FaultMember,
    JudgedAlert,
    Placement,
    TriageRecord,
    assemble,
    correlate,
    members_of,
    outranks_lead,
)
from incident_intelligence.remediation.domain.policy import plan_deferred

FIXTURES = Path(__file__).parent / "fixtures" / "recorded_alerts"
ENTRY_SERVICE = "chat-api"
EVIDENCE_WINDOW = timedelta(seconds=90)
SETTINGS = CorrelationSettings(timedelta(seconds=60), timedelta(seconds=10))
USAGE_SIGNATURE = "usage-service POST /v1/quota-reservations"
SATURATION = {"POOL_PENDING", "POOL_TIMEOUT"}


def at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def load(name: str, since: str | None = None) -> list[JudgedAlert]:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    detected = {item["incident_id"]: at(item["detected_at"]) for item in data["incidents"]}
    rows = []
    for alert in data["alerts"]:
        if since and alert["onset"] < since:
            continue
        incident = detected.get(alert["incident_id"]) if alert["incident_id"] else None
        received = at(alert["received_at"])
        rows.append(
            JudgedAlert(
                alert=AlertRef(
                    alert["alert_key"],
                    alert["signal"],
                    alert["service"],
                    at(alert["onset"]),
                    alert["threshold"],
                    alert["root_cause"],
                ),
                group_key=alert["group_key"],
                judged_at=max(received, incident) if incident else received,
                incident_id=UUID(alert["incident_id"]) if alert["incident_id"] else None,
                incident_detected_at=incident,
                path_services=frozenset({ENTRY_SERVICE}) if incident else frozenset(),
            )
        )
    return rows


def finished_at(name: str, root_service: str) -> datetime:
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return at(next(r["finished_at"] for r in data["remediations"] if r["root_service"] == root_service))


# --- 닫힌 장애가 직후 시작한 다른 장애를 흡수 (p18b 기록) ---


def closed_fault_case(resolved: bool):
    name = "closed_fault_absorbs_next"
    members = members_of([row for row in load(name) if row.alert.onset < at("2026-12-02T04:52:00+00:00")])
    old = [m for m in members if m.root_cause and m.root_cause.startswith("floci")]
    new = [m for m in members if m not in old]
    primary = min(old, key=lambda m: (m.onset, m.subject))
    fault = Fault(
        primary,
        tuple(old),
        "REMEDIATE",
        "NEW_SIGNATURE",
        active_until=finished_at(name, "floci"),
        resolved=resolved,
    )
    return fault, new


def test_recorded_unresolved_fault_still_correlates_everything():
    """진행 중(미해소) 장애의 흡수는 기존 동작 유지: 2차 증상 포함 규칙."""
    fault, new = closed_fault_case(resolved=False)
    now = at("2026-12-02T04:50:30+00:00")
    assert {a.placement for a in correlate(new, [fault], now, SETTINGS)} == {Placement.CORRELATE}


def test_recorded_resolved_fault_does_not_absorb_stronger_evidence_of_next_fault():
    fault, new = closed_fault_case(resolved=True)
    now = at("2026-12-02T04:50:30+00:00")
    assignments = correlate(new, [fault], now, SETTINGS)
    primaries = [a for a in assignments if a.placement is Placement.PRIMARY]
    assert len(primaries) == 1
    assert primaries[0].member.signature == USAGE_SIGNATURE  # 포화 신호 지지 서명
    new_primary = primaries[0].member
    saturated = [m for m in new if any(alert.signal in SATURATION for alert in m.alerts)]
    assert saturated  # 기록: 포화 알림 2건 (POOL_PENDING·POOL_TIMEOUT)
    for assignment in assignments:
        if assignment.member in saturated:  # 포화 근거는 닫힌 장애로 연결되지 않음
            assert assignment.primary in (None, new_primary)


def test_resolved_flag_from_store_blocks_absorption():
    fault, new = closed_fault_case(resolved=False)
    records = [
        TriageRecord(fault.primary.subject, "REMEDIATE", "NEW_SIGNATURE", fault.primary.incident_id),
        *(
            TriageRecord(m.subject, "CORRELATE", "SAME_FAULT", m.incident_id, fault.primary.incident_id)
            for m in fault.members
            if m is not fault.primary
        ),
    ]
    activity = {fault.primary.incident_id: fault.active_until}
    now = at("2026-12-02T04:50:30+00:00")
    for resolved, expected in (([], Placement.CORRELATE), ([fault.primary.incident_id], Placement.PRIMARY)):
        pending, faults = assemble([*fault.members, *new], records, activity, resolved)
        assert expected in {a.placement for a in correlate(pending, faults, now, SETTINGS)}


def member(root_cause: str, signal: str, service: str, onset: datetime) -> FaultMember:
    incident_id = uuid4()
    return FaultMember(
        subject=f"incident:{incident_id}",
        group_key=f"{signal}:{service}",
        detected_at=onset + timedelta(seconds=20),
        alerts=(
            AlertRef(f"{signal}:{service}@{onset.isoformat()}", signal, service, onset, 1.0, root_cause),
        ),
        incident_id=incident_id,
        root_cause=root_cause,
        path_services=frozenset({ENTRY_SERVICE, service}),
    )


T0 = datetime(2026, 12, 9, 0, 0, tzinfo=UTC)
LATENCY = "llm-provider POST /v1/chat/completions latency"
CALLER = "agent-orchestrator invoke_agent timeout"
POOL = "usage-service POST /v1/quota-reservations timeout"


@pytest.mark.parametrize(
    ("root_cause", "signal", "service", "stronger"),
    [
        (POOL, "POOL_PENDING", "usage-service", True),  # 포화 > 지연
        (CALLER, "ERROR_RATIO", "agent-orchestrator", True),  # 오류 > 지연
        (
            "llm-provider POST /v1/other latency",
            "LATENCY_P95",
            "llm-gateway",
            False,
        ),  # 같은 등급: 잔여 지연 합침
        (LATENCY, "LATENCY_P95", "chat-api", False),  # 같은 서명
    ],
)
def test_outranks_lead_only_for_other_signature_with_stronger_evidence(root_cause, signal, service, stronger):
    lead = member(LATENCY, "LATENCY_P95", "llm-gateway", T0)
    assert outranks_lead(member(root_cause, signal, service, T0 + timedelta(seconds=30)), [lead]) is stronger


def test_resolved_fault_keeps_absorbing_same_class_members():
    lead = member(POOL, "POOL_PENDING", "usage-service", T0)
    fault = Fault(
        lead, (lead,), "REMEDIATE", "NEW_SIGNATURE", active_until=T0 + timedelta(seconds=90), resolved=True
    )
    same_class = member("floci POST / timeout", "TIMEOUT", "agent-orchestrator", T0 + timedelta(seconds=100))
    caller = member(CALLER, "ERROR_RATIO", "agent-orchestrator", T0 + timedelta(seconds=100))
    now = T0 + timedelta(minutes=10)
    assert [a.placement for a in correlate([same_class], [fault], now, SETTINGS)] == [Placement.CORRELATE]
    assert [a.placement for a in correlate([caller], [fault], now, SETTINGS)] == [Placement.CORRELATE]


def test_unresolved_fault_never_splits_on_stronger_evidence():
    lead = member(LATENCY, "LATENCY_P95", "llm-gateway", T0)
    fault = Fault(lead, (lead,), "REMEDIATE", "NEW_SIGNATURE", active_until=T0 + timedelta(seconds=90))
    pool = member(POOL, "POOL_PENDING", "usage-service", T0 + timedelta(seconds=30))
    assert [a.placement for a in correlate([pool], [fault], T0 + timedelta(minutes=10), SETTINGS)] == [
        Placement.CORRELATE
    ]


# --- 장애 직전 지연 잔여가 대표를 선점 (p21b·p10b 기록) ---


@pytest.mark.parametrize(
    ("name", "since"),
    [
        ("residual_latency_precedes", None),
        ("residual_latency_second_occurrence", "2026-12-01T10:55:00+00:00"),
    ],
)
def test_recorded_residual_latency_does_not_preempt_saturation_lead(name, since):
    rows = load(name, since)
    members = members_of(rows)
    first_saturation = min(r.alert.onset for r in rows if r.alert.signal in SATURATION)
    early = [m for m in members if m.onset < first_saturation]
    assert early
    primary = min(
        early, key=lambda m: (m.detected_at, m.subject)
    )  # 기록: 분류 시점 대표 = 먼저 도착한 지연 잔여
    assert primary.signature == "llm-provider POST /v1/chat/completions"
    now = primary.detected_at + timedelta(seconds=30)
    before = Fault(primary, tuple(early), "REMEDIATE", "NEW_SIGNATURE")
    assert before.lead.signature != USAGE_SIGNATURE  # 포화 근거 도착 전 대표는 다른 서비스
    assert plan_deferred(before, before.lead, now, EVIDENCE_WINDOW)  # 포화 근거 도착 대기
    after = Fault(primary, tuple(members), "REMEDIATE", "NEW_SIGNATURE")
    assert after.lead.signature == USAGE_SIGNATURE  # 도착 후 대표 재선정
    assert not plan_deferred(after, after.lead, now, EVIDENCE_WINDOW)
