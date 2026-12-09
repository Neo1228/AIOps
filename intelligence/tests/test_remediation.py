"""조치 자동화 (P8-02): 자율도 정책 행렬, runbook 선택, 실행·확인·되돌림, 승인 게이트·시간 초과, 대상 호출 어댑터."""

import io
import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from incident_intelligence.monitoring.domain.fault_correlation import AlertRef, Fault, FaultMember
from incident_intelligence.remediation.adapters.runbook_catalog import (
    DEFAULT_CATALOG,
    load_catalog,
    parse_catalog,
)
from incident_intelligence.remediation.adapters.target_actions import TargetActions
from incident_intelligence.remediation.application.decide_approval import ApprovalError, decide_approval
from incident_intelligence.remediation.application.ports import StepResult
from incident_intelligence.remediation.application.run_remediation import RunRemediation
from incident_intelligence.remediation.domain.policy import (
    Confidence,
    Novelty,
    autonomy,
    confidence_of,
    structural_preapproval,
)
from incident_intelligence.remediation.domain.remediation import (
    InvalidTransitionError,
    Reason,
    Remediation,
    State,
    Transition,
)
from incident_intelligence.remediation.domain.runbook import Catalog, Check, Level, Step, StepKind

T0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
ROOT = "usage-service POST /v1/quota-reservations timeout"

CATALOG = parse_catalog(
    {
        "endpoints": {"svc": "http://svc", "ssm": "http://ssm"},
        "runbook": [
            {
                "name": "restore-setting",
                "service": "usage-service",
                "signals": ["POOL_PENDING"],
                "autonomy": "L3",
                "blast_radius": "service",
                "reversible": True,
                "verify_seconds": 60,
                "check": {"parameter": "/p", "differs_from": "10"},
                "action": {"kind": "ssm-put", "parameter": "/p", "value": "10"},
                "rollback": {"kind": "ssm-restore", "parameter": "/p"},
            },
            {
                "name": "drain-connections",
                "service": "usage-service",
                "signals": ["POOL_PENDING", "TIMEOUT"],
                "autonomy": "L3",
                "blast_radius": "service",
                "reversible": True,
                "verify_seconds": 60,
                "action": {"kind": "http", "endpoint": "svc", "method": "DELETE", "path": "/ops/drain"},
                "rollback": {"kind": "http", "endpoint": "svc", "method": "POST", "path": "/ops/restore"},
            },
        ],
    }
)


# --- 정책 행렬 ---


@pytest.mark.parametrize(
    ("runbook", "confidence", "novelty", "verified", "expected"),
    [
        (Level.L3, Confidence.STRONG, Novelty.REPEAT, True, Level.L3),
        (Level.L3, Confidence.STRONG, Novelty.REPEAT, False, Level.L2),
        (Level.L3, Confidence.STRONG, Novelty.NEW, True, Level.L2),
        (Level.L3, Confidence.STRONG, Novelty.NEW, False, Level.L2),
        (Level.L3, Confidence.INSUFFICIENT, Novelty.REPEAT, True, Level.L1),
        (Level.L3, Confidence.INSUFFICIENT, Novelty.NEW, False, Level.L1),
        (Level.L2, Confidence.STRONG, Novelty.REPEAT, True, Level.L2),
        (Level.L2, Confidence.STRONG, Novelty.NEW, False, Level.L2),
        (Level.L0, Confidence.STRONG, Novelty.REPEAT, True, Level.L0),
        (None, Confidence.STRONG, Novelty.REPEAT, True, Level.L1),
        (None, Confidence.INSUFFICIENT, Novelty.NEW, False, Level.L1),
    ],
)
def test_autonomy_is_min_of_runbook_and_confidence_cap(runbook, confidence, novelty, verified, expected):
    assert autonomy(runbook, confidence, novelty, verified) is expected


@pytest.mark.parametrize(
    ("requires_approval", "reversible", "radius", "has_history", "verified", "expected"),
    [
        (False, True, "service", False, False, Level.L3),  # 이력 0건 + 사전 승인
        (False, True, "service", True, True, Level.L3),  # 최신 VERIFIED
        (False, True, "service", True, False, Level.L2),  # 최신 실패 → 승인
        (False, False, "service", False, False, Level.L2),  # 되돌림 불가
        (False, True, "host", False, False, Level.L2),  # 범위 초과
        (True, True, "service", False, False, Level.L2),  # 승인 필요
    ],
)
def test_preapproved_runbook_needs_reversible_service_scope(
    requires_approval, reversible, radius, has_history, verified, expected
):
    level = autonomy(
        Level.L3,
        Confidence.STRONG,
        Novelty.NEW,
        verified,
        requires_approval=requires_approval,
        reversible=reversible,
        blast_radius=radius,
        has_history=has_history,
    )
    assert level is expected


def test_reversible_runbook_requires_rollback_step():
    with pytest.raises(ValueError):
        parse_catalog(
            {
                "endpoints": {"ssm": "http://ssm"},
                "runbook": [
                    {
                        "name": "no-rollback",
                        "service": "usage-service",
                        "signals": ["POOL_PENDING"],
                        "autonomy": "L3",
                        "blast_radius": "service",
                        "reversible": True,
                        "verify_seconds": 30,
                        "action": {"kind": "ssm-put", "parameter": "/p", "value": "1"},
                    }
                ],
            }
        )


def alert(key: str, root_cause: str | None, signal: str = "TIMEOUT", service: str = "chat-api") -> AlertRef:
    return AlertRef(key, signal, service, T0, 1.0, root_cause)


SIG = "usage-service POST /v1/quota-reservations"


def test_confidence_needs_top_class_support_without_equal_rival():
    assert confidence_of(SIG, [alert("a", ROOT), alert("b", ROOT)]) is Confidence.STRONG
    assert confidence_of(SIG, [alert("a", ROOT)]) is Confidence.INSUFFICIENT
    caller = "agent-orchestrator invoke_agent timeout"
    rivals = [alert("a", ROOT), alert("b", ROOT), alert("c", caller), alert("d", caller), alert("e", caller)]
    assert confidence_of(SIG, rivals) is Confidence.INSUFFICIENT  # 같은 등급(오류) 경쟁 서명 우세
    # 포화 신호 2건 지지 → 오류 등급 호출 측 후보가 많아도 충분 (EXP-0014 1차 시험 형태)
    saturation = [
        alert("p", ROOT, "POOL_PENDING", "usage-service"),
        alert("q", ROOT, "POOL_TIMEOUT", "usage-service"),
    ]
    assert confidence_of(SIG, saturation + rivals[2:]) is Confidence.STRONG
    latency = "llm-provider POST /v1/chat/completions latency"
    assert confidence_of(SIG, [alert("a", ROOT), alert("b", ROOT), alert("c", latency)]) is Confidence.STRONG
    assert confidence_of(None, [alert("a", None)]) is Confidence.INSUFFICIENT


def test_transition_rules():
    remediation = Remediation(
        uuid4(),
        uuid4(),
        "s",
        "usage-service",
        None,
        None,
        Level.L1,
        Confidence.STRONG,
        Novelty.NEW,
        State.PROPOSED,
        T0,
    )
    paged, transition = remediation.to(State.PAGED, "remediation", Reason.NO_RUNBOOK, T0)
    assert paged.finished_at == T0 and transition.pages_human
    with pytest.raises(InvalidTransitionError):
        paged.to(State.EXECUTING, "x", Reason.APPROVED, T0)
    with pytest.raises(ValueError):
        replace(remediation, level=Level.L3)  # L3는 runbook 필수


# --- 실행기 (가짜 저장소·호출·지표) ---


@dataclass
class InMemoryRemediations:
    faults: list[Fault] = field(default_factory=list)
    items: dict[UUID, Remediation] = field(default_factory=dict)
    transitions: list[Transition] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)
    latest: dict[tuple[str, str], tuple[str, str | None]] = field(default_factory=dict)

    def __post_init__(self) -> None:  # 분류 결정 REPEAT = 같은 서명의 이전 장애 존재
        self.seen |= {f.signature or "" for f in self.faults if f.reason == "REPEAT_SIGNATURE"}

    def signature_seen(self, signature: str, exclude_incident: UUID) -> bool:
        return signature in self.seen or any(
            i.signature == signature and i.incident_id != exclude_incident for i in self.items.values()
        )

    def runbook_latest(self, name: str, signature: str) -> tuple[str, str | None] | None:
        history = [i for i in self.items.values() if i.runbook == name and i.signature == signature]
        if history:
            latest = max(history, key=lambda i: (i.proposed_at, str(i.remediation_id)))
            return latest.state.value, latest.runbook_fingerprint
        return self.latest.get((name, signature))

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield

    def handed_off_faults(self) -> list[Fault]:
        planned = {item.incident_id for item in self.items.values()}
        return [fault for fault in self.faults if fault.incident_id not in planned]

    def add(self, remediation: Remediation, transitions: Sequence[Transition]) -> bool:
        if any(item.incident_id == remediation.incident_id for item in self.items.values()):
            return False
        self.items[remediation.remediation_id] = remediation
        self.transitions += transitions
        return True

    def update(self, remediation: Remediation, transition: Transition, expected: State) -> bool:
        current = self.items[remediation.remediation_id]
        if current.state is not expected:
            return False
        self.items[remediation.remediation_id] = replace(
            remediation, saved=current.saved or remediation.saved
        )
        self.transitions.append(transition)
        return True

    def claim_start(self, remediation: Remediation) -> bool:
        current = self.items[remediation.remediation_id]
        if current.state is not State.EXECUTING or current.started_at is not None:
            return False
        self.items[remediation.remediation_id] = replace(
            current, started_at=remediation.started_at, verify_deadline=remediation.verify_deadline
        )
        return True

    def save_rollback_input(self, remediation_id: UUID, saved: Mapping[str, str]) -> None:
        self.items[remediation_id] = replace(self.items[remediation_id], saved=dict(saved))

    def active(self) -> list[Remediation]:
        return [i for i in self.items.values() if i.state in (State.AWAITING_APPROVAL, State.EXECUTING)]

    def get(self, remediation_id: UUID) -> Remediation | None:
        return self.items.get(remediation_id)

    def reasons(self) -> list[tuple[State | None, State, Reason]]:
        return [(t.from_state, t.to_state, t.reason) for t in self.transitions]


@dataclass
class FakeRunner:
    setting: str = "10"
    fail: bool = False
    calls: list[str] = field(default_factory=list)

    def run(self, step: Step, saved: Mapping[str, str]) -> StepResult:
        self.calls.append(step.describe())
        if self.fail:
            return StepResult(False, "503")
        if step.kind is StepKind.SSM_PUT:
            previous, self.setting = self.setting, step.value or ""
            assert step.parameter is not None
            return StepResult(True, "put", {f"previous:{step.parameter}": previous})
        if step.kind is StepKind.SSM_RESTORE:
            self.setting = saved[f"previous:{step.parameter}"]
        return StepResult(True, "ok")

    def check(self, check: Check) -> bool:
        return check.matches(self.setting)


@dataclass
class FakeProbe:
    values: dict[str, dict[str, float]]

    def current(self, signal: str) -> Mapping[str, float]:
        return self.values.get(signal, {})


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def fault(reason: str = "REPEAT_SIGNATURE", support: int = 2, signal: str = "POOL_PENDING") -> Fault:
    refs = tuple(
        AlertRef(f"k{i}", signal if i == 0 else "POOL_TIMEOUT", "usage-service", T0, 1.0, ROOT)
        for i in range(support)
    )
    primary = FaultMember("incident:x", "g", T0, refs, uuid4(), ROOT)
    return Fault(primary, (primary,), "REMEDIATE", reason)


def make(
    store: InMemoryRemediations,
    runner: FakeRunner,
    probe: FakeProbe,
    clock: Clock,
    catalog: Catalog = CATALOG,
):
    notices: list[Transition] = []
    loop = RunRemediation(
        store,
        catalog,
        runner,
        probe,
        lambda _remediation, transition: notices.append(transition),
        approval_timeout=timedelta(seconds=120),
        clock=clock,
    )
    return loop, notices


DRIFT_CATALOG = parse_catalog(
    {
        "endpoints": {"ssm": "http://ssm"},
        "runbook": [
            {
                "name": "restore-value",
                "service": "usage-service",
                "signals": ["POOL_PENDING", "POOL_TIMEOUT"],
                "autonomy": "L3",
                "blast_radius": "service",
                "reversible": True,
                "verify_seconds": 60,
                "check": {"parameter": "/p", "below": "10"},
                "action": {"kind": "ssm-put", "parameter": "/p", "value": "10"},
                "rollback": {"kind": "ssm-restore", "parameter": "/p"},
            },
            {
                "name": "raise-value",
                "service": "usage-service",
                "signals": ["POOL_PENDING", "POOL_TIMEOUT"],
                "autonomy": "L3",
                "blast_radius": "service",
                "reversible": True,
                "verify_seconds": 60,
                "check": {"parameter": "/p", "differs_from": "20"},
                "action": {"kind": "ssm-put", "parameter": "/p", "value": "20"},
                "rollback": {"kind": "ssm-restore", "parameter": "/p"},
            },
        ],
    }
)


def value_catalog(value: str) -> Catalog:
    return parse_catalog(
        {
            "endpoints": {"ssm": "http://ssm"},
            "runbook": [
                {
                    "name": "set-value",
                    "service": "usage-service",
                    "signals": ["POOL_PENDING", "POOL_TIMEOUT"],
                    "autonomy": "L3",
                    "blast_radius": "service",
                    "reversible": True,
                    "verify_seconds": 60,
                    "requires_approval": True,  # 운영자 승인 요구: 구조적 사전 승인 무시 (ADR-0072)
                    "check": {"parameter": "/p", "differs_from": "0"},
                    "action": {"kind": "ssm-put", "parameter": "/p", "value": value},
                    "rollback": {"kind": "ssm-restore", "parameter": "/p"},
                }
            ],
        }
    )


def test_runbook_fingerprint_tracks_definition_values():
    first = value_catalog("10").runbooks[0]
    same = value_catalog("10").runbooks[0]
    changed = value_catalog("11").runbooks[0]
    assert first.fingerprint() == same.fingerprint()
    assert first.fingerprint() != changed.fingerprint()


def test_definition_change_requires_approval_again():
    store, runner, probe, clock = (
        InMemoryRemediations([fault()]),
        FakeRunner(setting="5"),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock, catalog=value_catalog("10"))
    loop.run()
    (first,) = store.items.values()
    assert first.state is State.AWAITING_APPROVAL  # 이력 0건
    decide_approval(store, first.remediation_id, True, "operator", clock.now)
    clock.advance(15)
    loop.run()
    probe.values = dict(NORMAL)
    clock.advance(15)
    loop.run()
    assert store.get(first.remediation_id).state is State.VERIFIED

    store.faults.append(fault())  # 정의 변경 후 같은 서명·runbook
    loop, _ = make(store, runner, probe, clock, catalog=value_catalog("11"))
    loop.run()
    second = next(i for i in store.items.values() if i.incident_id == store.faults[-1].incident_id)
    assert (second.level, second.state) == (Level.L2, State.AWAITING_APPROVAL)


def test_check_below_rejects_ambiguous_conditions():
    with pytest.raises(ValueError):
        Check("/p")
    with pytest.raises(ValueError):
        Check("/p", differs_from="10", below="10")
    assert Check("/p", below="10").matches("not-a-number") is False


@pytest.mark.parametrize(
    ("setting", "expected_runbook", "expected_calls"),
    [
        ("2", "restore-value", ["ssm-put /p=10"]),
        ("10", "raise-value", ["ssm-put /p=20"]),
    ],
)
def test_drift_restore_selected_before_raise_by_current_value(setting, expected_runbook, expected_calls):
    store, runner, probe, clock = (
        InMemoryRemediations(
            [fault()],
            latest={
                ("restore-value", SIG): ("VERIFIED", fingerprint_of(DRIFT_CATALOG, "restore-value")),
                ("raise-value", SIG): ("VERIFIED", fingerprint_of(DRIFT_CATALOG, "raise-value")),
            },
        ),
        FakeRunner(setting=setting),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock, catalog=DRIFT_CATALOG)
    loop.run()
    (item,) = store.items.values()
    assert item.runbook == expected_runbook and runner.calls == expected_calls


def fingerprint_of(catalog: Catalog, name: str) -> str:
    return next(runbook for runbook in catalog.runbooks if runbook.name == name).fingerprint()


ABNORMAL = {"POOL_PENDING": {"usage-service": 5.0}, "POOL_TIMEOUT": {"usage-service": 3.0}}
NORMAL = {"POOL_PENDING": {"usage-service": 0.0}, "POOL_TIMEOUT": {"usage-service": 0.0}}


def test_repeat_signature_auto_remediates_and_verifies_without_human():
    store, runner, probe, clock = (
        InMemoryRemediations(
            [fault()],
            latest={("drain-connections", SIG): ("VERIFIED", fingerprint_of(CATALOG, "drain-connections"))},
        ),
        FakeRunner(),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    assert (item.runbook, item.level, item.state) == ("drain-connections", Level.L3, State.EXECUTING)
    assert runner.calls == ["DELETE svc/ops/drain"]  # 적용 조건 미충족 runbook(설정 정상) 건너뜀
    clock.advance(15)
    loop.run()
    assert store.items[item.remediation_id].state is State.EXECUTING  # 신호 아직 이상
    probe.values = dict(NORMAL)
    clock.advance(15)
    loop.run()
    done = store.items[item.remediation_id]
    assert done.state is State.VERIFIED and done.finished_at == clock.now
    assert notices == []  # 사람 개입 0
    assert [r for _, _, r in store.reasons()] == [
        Reason.PROPOSED,
        Reason.AUTONOMOUS,
        Reason.ACTION_EXECUTED,
        Reason.SIGNALS_NORMAL,
    ]
    assert len(runner.calls) == 1  # 최대 1회 실행


def test_new_signature_waits_for_approval_then_executes():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    assert item.state is State.AWAITING_APPROVAL and item.level is Level.L2
    assert [n.requests_approval for n in notices] == [True]
    assert runner.calls == []
    decided = decide_approval(store, item.remediation_id, True, "operator", clock.now)
    assert decided.reason is Reason.APPROVED and decided.actor == "operator"
    with pytest.raises(ApprovalError):
        decide_approval(store, item.remediation_id, True, "operator", clock.now)  # 이미 처리
    loop.run()
    loop.run()
    assert store.items[item.remediation_id].state is State.VERIFIED
    assert runner.calls == ["DELETE svc/ops/drain"]


def test_approval_timeout_pages_and_late_approval_is_refused():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    clock.advance(119)
    loop.run()
    assert store.items[item.remediation_id].state is State.AWAITING_APPROVAL
    clock.advance(1)
    with pytest.raises(ApprovalError):
        decide_approval(store, item.remediation_id, True, "operator", clock.now)
    loop.run()
    paged = store.items[item.remediation_id]
    assert (paged.state, paged.reason) == (State.PAGED, Reason.APPROVAL_TIMEOUT)
    assert [n.pages_human for n in notices] == [False, True]
    assert runner.calls == []


def test_reject_pages_without_extra_notification():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    transition = decide_approval(store, item.remediation_id, False, "operator", clock.now)
    assert transition.to_state is State.PAGED and not transition.pages_human
    loop.run()
    assert runner.calls == [] and len(notices) == 1


def latency_fault() -> Fault:
    root = "llm-provider POST /v1/chat/completions latency"
    refs = tuple(AlertRef(f"l{i}", "LATENCY_P95", "llm-gateway", T0, 9.0, root) for i in range(2))
    primary = FaultMember("incident:lat", "g", T0, refs, uuid4(), root)
    return Fault(primary, (primary,), "REMEDIATE", "NEW_SIGNATURE")


def test_latency_only_lead_waits_for_stronger_evidence():
    store, runner, probe, clock = (
        InMemoryRemediations([latency_fault()]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock)
    assert loop.run() == []  # 지연 근거만 → 포화·오류 근거 대기
    clock.advance(59)
    assert loop.run() == []
    clock.advance(91)  # 포화 근거 대기(90초)·자기 해소 확인 상한 경과 → 계획 (runbook 없음 = L1 호출)
    loop.run()
    (item,) = store.items.values()
    assert (item.level, item.state) == (Level.L1, State.PAGED)
    assert runner.calls == []


def error_fault() -> Fault:
    refs = tuple(AlertRef(f"e{i}", "ERROR_RATIO", "agent-orchestrator", T0, 0.9, ROOT) for i in range(2))
    primary = FaultMember("incident:err", "g", T0, refs, uuid4(), ROOT)
    return Fault(primary, (primary,), "REMEDIATE", "NEW_SIGNATURE")


def test_error_only_lead_waits_for_saturation_evidence():
    store, runner, probe, clock = (
        InMemoryRemediations([error_fault()]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock)
    assert loop.run() == []  # 포화 근거 없음 → 대기
    clock.advance(60)
    loop.run()  # 포화 근거 대기 상한 경과
    clock.advance(60)
    loop.run()  # 자기 해소 확인 상한 경과 → 계획 (신호 일치 runbook 없음 = L1 호출)
    (item,) = store.items.values()
    assert (item.runbook, item.level, item.state) == (None, Level.L1, State.PAGED)


def test_self_resolved_fault_closes_without_page():
    store, runner, probe, clock = (
        InMemoryRemediations([error_fault()]),
        FakeRunner(),
        FakeProbe({"ERROR_RATIO": {"agent-orchestrator": 0.0}}),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    assert loop.run() == []  # 포화 근거 대기
    clock.advance(90)
    loop.run()
    (item,) = store.items.values()
    assert (item.state, item.reason) == (State.VERIFIED, Reason.SIGNALS_NORMAL)
    assert runner.calls == [] and notices == []


def test_sustained_fault_without_runbook_pages():
    store, runner, probe, clock = (
        InMemoryRemediations([error_fault()]),
        FakeRunner(),
        FakeProbe({"ERROR_RATIO": {"agent-orchestrator": 0.9}}),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    assert loop.run() == []
    clock.advance(60)
    assert loop.run() == []  # 자기 해소 확인 대기
    clock.advance(60)
    loop.run()
    (item,) = store.items.values()
    assert (item.state, item.reason) == (State.PAGED, Reason.NO_RUNBOOK)
    assert [n.pages_human for n in notices] == [True]


def test_runbook_verified_uses_latest_outcome():
    store, runner, probe, clock = (
        InMemoryRemediations([fault()]),
        FakeRunner(),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock)
    loop.run()
    (first,) = store.items.values()
    assert first.state is State.AWAITING_APPROVAL  # 이력 0건 → 승인
    decide_approval(store, first.remediation_id, True, "operator", clock.now)
    clock.advance(15)
    loop.run()
    probe.values = dict(NORMAL)
    clock.advance(15)
    loop.run()
    assert store.get(first.remediation_id).state is State.VERIFIED

    runner.fail = True  # 두 번째: 최신 VERIFIED → L3, 실행 실패
    store.faults.append(fault())
    loop.run()
    second = next(i for i in store.items.values() if i.incident_id == store.faults[-1].incident_id)
    assert (second.level, second.state) == (Level.L3, State.PAGED)
    assert second.remediation_id != first.remediation_id

    runner.fail = False  # 세 번째: 최신 결과 PAGED → L2 승인
    store.faults.append(fault())
    loop.run()
    third = next(i for i in store.items.values() if i.incident_id == store.faults[-1].incident_id)
    assert third.remediation_id != second.remediation_id
    assert (third.level, third.state) == (Level.L2, State.AWAITING_APPROVAL)


def test_repeat_signature_without_verified_runbook_history_requires_approval():
    store, runner, probe, clock = (
        InMemoryRemediations([fault()]),
        FakeRunner(),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    assert (item.novelty, item.level, item.state) == (Novelty.REPEAT, Level.L2, State.AWAITING_APPROVAL)
    assert runner.calls == []


def test_verification_failure_rolls_back_then_pages():
    store, runner, probe, clock = (
        InMemoryRemediations(
            [fault()],
            latest={("restore-setting", SIG): ("VERIFIED", fingerprint_of(CATALOG, "restore-setting"))},
        ),
        FakeRunner(setting="3"),
        FakeProbe(ABNORMAL),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (item,) = store.items.values()
    assert item.runbook == "restore-setting" and runner.setting == "10"
    assert store.items[item.remediation_id].saved == {"previous:/p": "3"}
    clock.advance(59)
    loop.run()
    assert store.items[item.remediation_id].state is State.EXECUTING
    clock.advance(1)
    loop.run()
    final = store.items[item.remediation_id]
    assert (final.state, final.reason) == (State.PAGED, Reason.VERIFICATION_FAILED)
    assert runner.setting == "3"  # 조치 전 값 복원
    assert [(a, b) for a, b, _ in store.reasons()][-2:] == [
        (State.EXECUTING, State.ROLLED_BACK),
        (State.ROLLED_BACK, State.PAGED),
    ]
    assert [n.pages_human for n in notices] == [True]


def test_action_failure_pages_and_no_runbook_pages_at_l1():
    store, runner, probe, clock = (
        InMemoryRemediations(
            [fault()],
            latest={("drain-connections", SIG): ("VERIFIED", fingerprint_of(CATALOG, "drain-connections"))},
        ),
        FakeRunner(fail=True),
        FakeProbe(NORMAL),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock)
    loop.run()
    (final,) = store.items.values()
    assert (final.state, final.reason) == (State.PAGED, Reason.ACTION_FAILED)
    assert [r for _, _, r in store.reasons()] == [Reason.PROPOSED, Reason.AUTONOMOUS, Reason.ACTION_FAILED]

    other = InMemoryRemediations([fault(signal="ERROR_RATIO", support=1)])  # 일치 runbook 없음 + 근거 부족
    clock = Clock()
    loop, notices = make(other, FakeRunner(), FakeProbe(NORMAL), clock)
    loop.run()
    assert other.items == {}  # 근거 누적 대기
    clock.advance(60)
    loop.run()
    clock.advance(60)  # 자기 해소 확인 상한 경과
    loop.run()
    (unmatched,) = other.items.values()
    assert (unmatched.level, unmatched.state, unmatched.reason) == (Level.L1, State.PAGED, Reason.NO_RUNBOOK)
    assert [n.pages_human for n in notices] == [True]


def test_insufficient_evidence_caps_at_l1_even_with_runbook():
    store, clock = InMemoryRemediations([fault(support=1)]), Clock()
    loop, notices = make(store, FakeRunner(), FakeProbe(NORMAL), clock)
    loop.run()
    clock.advance(89)
    loop.run()
    assert store.items == {}
    clock.advance(1)
    loop.run()
    (item,) = store.items.values()
    assert (item.runbook, item.level, item.reason) == (
        "drain-connections",
        Level.L1,
        Reason.INSUFFICIENT_EVIDENCE,
    )
    assert item.state is State.PAGED


def test_plan_waits_for_evidence_and_uses_late_strong_root():
    caller = "agent-orchestrator invoke_agent timeout"
    first = FaultMember(
        "incident:a",
        "g1",
        T0,
        (AlertRef("c1", "LATENCY_P95", "usage-service", T0, 1.0, caller),),
        uuid4(),
        caller,
    )
    store, clock = InMemoryRemediations([Fault(first, (first,), "REMEDIATE", "NEW_SIGNATURE")]), Clock()
    loop, notices = make(store, FakeRunner(), FakeProbe(NORMAL), clock)
    loop.run()
    assert store.items == {}  # 근거 1건: 누적 대기, 호출 없음
    later = FaultMember(
        "incident:b",
        "g2",
        T0,
        (
            AlertRef("p1", "POOL_PENDING", "usage-service", T0, 1.0, ROOT),
            AlertRef("p2", "POOL_TIMEOUT", "usage-service", T0, 1.0, ROOT),
        ),
        uuid4(),
        ROOT,
    )
    store.faults = [Fault(first, (first, later), "REMEDIATE", "NEW_SIGNATURE")]
    clock.advance(30)
    loop.run()
    (item,) = store.items.values()
    assert (item.signature, item.root_service, item.runbook) == (SIG, "usage-service", "drain-connections")
    assert (item.confidence, item.novelty, item.level) == (Confidence.STRONG, Novelty.NEW, Level.L2)


# --- 목록·대상 호출 어댑터 ---


def test_testbed_catalog_prefers_drift_restore_then_raise():
    catalog = load_catalog(DEFAULT_CATALOG)
    restore, raise_pool = catalog.candidates("usage-service", {"POOL_PENDING"})
    assert (restore.name, restore.check.below, restore.actions[0].value) == (
        "restore-db-pool-size",
        "10",
        "10",
    )
    assert (raise_pool.name, raise_pool.autonomy) == ("raise-db-pool-size", Level.L3)
    assert raise_pool.requires_approval is False and restore.requires_approval is False
    assert raise_pool.actions[0].kind is StepKind.SSM_PUT and raise_pool.rollback is not None
    (provider,) = catalog.candidates("llm-provider", {"TIMEOUT"})
    assert provider.name == "raise-provider-timeout-chain" and len(provider.actions) == 2
    assert all(
        step.kind is not StepKind.HTTP for r in catalog.runbooks for step in (*r.actions, *(r.rollback or ()))
    )


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes = b"{}", status: int = 204) -> None:
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_target_actions_http_and_ssm_put_restore():
    requests = []
    store = {"/p": "3"}

    def opener(request, timeout):
        requests.append((request.get_method(), request.full_url, request.headers.get("X-amz-target")))
        if request.full_url.startswith("http://ssm"):
            body = json.loads(request.data)
            if request.headers["X-amz-target"].endswith("GetParameter"):
                return FakeResponse(json.dumps({"Parameter": {"Value": store[body["Name"]]}}).encode(), 200)
            store[body["Name"]] = body["Value"]
        return FakeResponse()

    actions = TargetActions({"svc": "http://svc/", "ssm": "http://ssm"}, opener=opener)
    http = actions.run(Step(StepKind.HTTP, endpoint="svc", method="DELETE", path="/ops/drain"), {})
    assert http.ok and requests[0][:2] == ("DELETE", "http://svc/ops/drain")
    put = actions.run(Step(StepKind.SSM_PUT, parameter="/p", value="10"), {})
    assert put.ok and put.saved == {"previous:/p": "3"} and store["/p"] == "10"
    assert actions.check(Check("/p", "10")) is False
    restored = actions.run(Step(StepKind.SSM_RESTORE, parameter="/p"), put.saved)
    assert restored.ok and store["/p"] == "3"
    assert not actions.run(Step(StepKind.SSM_RESTORE, parameter="/p"), {}).ok


def test_target_actions_reports_failure_without_raising():
    def opener(request, timeout):
        raise OSError("connection refused")

    result = TargetActions({"svc": "http://svc"}, opener=opener).run(
        Step(StepKind.HTTP, endpoint="svc", method="DELETE", path="/x"), {}
    )
    assert not result.ok and "connection refused" in result.detail


def test_multi_step_actions_apply_in_order_and_rollback_in_reverse():
    catalog = parse_catalog(
        {
            "endpoints": {"ssm": "http://ssm"},
            "runbook": [
                {
                    "name": "raise-chain",
                    "service": "usage-service",
                    "signals": ["POOL_PENDING", "POOL_TIMEOUT"],
                    "autonomy": "L3",
                    "blast_radius": "service",
                    "reversible": True,
                    "verify_seconds": 60,
                    "requires_approval": False,
                    "actions": [
                        {"kind": "ssm-put", "parameter": "/p", "value": "10"},
                        {"kind": "ssm-put", "parameter": "/q", "value": "20"},
                    ],
                    "rollbacks": [
                        {"kind": "ssm-restore", "parameter": "/p"},
                        {"kind": "ssm-restore", "parameter": "/q"},
                    ],
                }
            ],
        }
    )
    clock = Clock()
    store = InMemoryRemediations([fault()])
    runner = FakeRunner(setting="1")
    loop, _ = make(store, runner, FakeProbe({"POOL_PENDING": {"usage-service": 1.0}}), clock, catalog)
    loop.run()
    assert runner.calls == ["ssm-put /p=10", "ssm-put /q=20"]
    (item,) = store.items.values()
    assert item.saved == {"previous:/p": "1", "previous:/q": "10"}
    clock.advance(61)
    loop.run()
    assert runner.calls[-2:] == ["ssm-restore /q", "ssm-restore /p"]
    (rolled,) = store.items.values()
    assert rolled.state is State.PAGED
    assert (State.ROLLED_BACK, State.PAGED, Reason.VERIFICATION_FAILED) in store.reasons()


# --- 구조적 사전 승인: 운영자 선언 없는 runbook의 첫 발생 L3 (ADR-0072) ---


def runbook_entry(**overrides) -> dict:
    entry = {
        "name": "set-value",
        "service": "usage-service",
        "signals": ["POOL_PENDING", "POOL_TIMEOUT", "ERROR_RATIO"],
        "autonomy": "L3",
        "blast_radius": "service",
        "reversible": True,
        "verify_seconds": 60,
        "check": {"parameter": "/p", "differs_from": "20"},
        "action": {"kind": "ssm-put", "parameter": "/p", "value": "20"},
        "rollback": {"kind": "ssm-restore", "parameter": "/p"},
    }
    entry.update(overrides)
    return {k: v for k, v in entry.items() if v is not None}


def undeclared_catalog(**overrides) -> Catalog:
    return parse_catalog(
        {"endpoints": {"svc": "http://svc", "ssm": "http://ssm"}, "runbook": [runbook_entry(**overrides)]}
    )


@pytest.mark.parametrize(
    ("overrides", "derived"),
    [
        ({}, True),
        ({"check": None}, False),  # 적용 조건(조치 전 확인) 없음
        ({"blast_radius": "instance"}, False),  # 서비스 범위 아님
        (
            {
                "action": {"kind": "http", "endpoint": "svc", "method": "DELETE", "path": "/ops/drain"},
                "rollback": {"kind": "http", "endpoint": "svc", "method": "POST", "path": "/ops/restore"},
            },
            False,  # HTTP 조치: 조치 전 상태 복원 보장 없음 (재시작·배수류)
        ),
        ({"reversible": False, "rollback": None}, False),
        (
            {
                "actions": [
                    {"kind": "ssm-put", "parameter": "/p", "value": "20"},
                    {"kind": "ssm-put", "parameter": "/q", "value": "5"},
                ],
                "action": None,
                "rollback": {"kind": "ssm-restore", "parameter": "/p"},
            },
            False,  # 지정한 파라미터 일부만 복원
        ),
    ],
)
def test_derives_preapproval_needs_service_scope_check_and_exact_restore(overrides, derived):
    (runbook,) = undeclared_catalog(**overrides).runbooks
    assert runbook.requires_approval is None  # 운영자 미선언
    assert runbook.derives_preapproval() is derived


@pytest.mark.parametrize(
    ("requires_approval", "derived", "has_history", "verified", "expected"),
    [
        (None, True, False, False, Level.L3),  # 첫 발생 + 구조·근거 충족
        (None, True, True, True, Level.L3),  # 최신 VERIFIED
        (None, True, True, False, Level.L2),  # 최신 실행 실패 → 승인
        (None, False, False, False, Level.L2),  # 구조·근거 미충족
        (True, True, False, False, Level.L2),  # 운영자 승인 요구는 구조 조건보다 우선
        (False, False, False, False, Level.L2),  # 선언 사전 승인도 되돌림·서비스 범위 필수 (기존 규칙 불변)
    ],
)
def test_structural_preapproval_policy_matrix(requires_approval, derived, has_history, verified, expected):
    level = autonomy(
        Level.L3,
        Confidence.STRONG,
        Novelty.NEW,
        verified,
        requires_approval=requires_approval,
        reversible=derived,
        blast_radius="service" if derived else "host",
        has_history=has_history,
        derived_preapproval=derived,
    )
    assert level is expected


def test_structural_preapproval_requires_saturation_evidence_and_targets():
    (runbook,) = undeclared_catalog().runbooks
    saturated = [
        alert("p", ROOT, "POOL_PENDING", "usage-service"),
        alert("q", ROOT, "POOL_TIMEOUT", "usage-service"),
    ]
    errors = [
        alert("a", ROOT, "ERROR_RATIO", "usage-service"),
        alert("b", ROOT, "ERROR_RATIO", "usage-service"),
    ]
    assert structural_preapproval(runbook, SIG, saturated, 2) is True
    assert structural_preapproval(runbook, SIG, errors, 2) is False  # 오류 근거만: 호출 측 오류 선점 방지
    assert structural_preapproval(runbook, SIG, saturated, 0) is False  # 확인 대상 없음 = 신호 정상 확인 불가
    assert structural_preapproval(runbook, None, saturated, 2) is False
    (declared_true,) = undeclared_catalog(requires_approval=True).runbooks
    assert structural_preapproval(declared_true, SIG, saturated, 2) is False  # 운영자 요구 우선


def test_undeclared_runbook_first_occurrence_runs_at_l3_and_records_basis():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(setting="3"),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock, catalog=undeclared_catalog())
    loop.run()
    (item,) = store.items.values()
    assert (item.novelty, item.level, item.state) == (Novelty.NEW, Level.L3, State.EXECUTING)
    assert notices == []  # 승인 요청 0
    assert runner.calls == ["ssm-put /p=20"]
    proposed = next(t for t in store.transitions if t.reason is Reason.PROPOSED)
    assert proposed.detail["preapproval"] == "derived"


def test_undeclared_runbook_failed_verification_rolls_back_then_falls_back_to_approval():
    """안전 불변식: 확인 실패 = 값 복원 + 사람 호출, 같은 서명·정의의 다음 발생은 L2."""
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(setting="3"),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    catalog = undeclared_catalog()
    loop, notices = make(store, runner, probe, clock, catalog=catalog)
    loop.run()
    clock.advance(60)
    loop.run()
    (first,) = store.items.values()
    assert (first.state, first.reason) == (State.PAGED, Reason.VERIFICATION_FAILED)
    assert runner.setting == "3"  # 조치 전 값 복원
    assert [n.pages_human for n in notices] == [True]
    store.faults.append(fault())
    runner.setting = "3"
    loop, notices = make(store, runner, probe, clock, catalog=catalog)
    loop.run()
    second = next(i for i in store.items.values() if i.incident_id == store.faults[-1].incident_id)
    assert (second.level, second.state) == (Level.L2, State.AWAITING_APPROVAL)
    assert [n.requests_approval for n in notices] == [True]


def test_undeclared_runbook_changed_definition_returns_to_approval():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(setting="3"),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock, catalog=undeclared_catalog())
    loop.run()
    probe.values = dict(NORMAL)
    clock.advance(15)
    loop.run()
    (first,) = store.items.values()
    assert first.state is State.VERIFIED
    store.faults.append(fault())
    changed = undeclared_catalog(action={"kind": "ssm-put", "parameter": "/p", "value": "25"})
    runner.setting = "3"  # 첫 조치 뒤 설정 원복 가정: 적용 조건 재충족
    loop, _ = make(store, runner, FakeProbe(dict(ABNORMAL)), clock, catalog=changed)
    loop.run()
    second = next(i for i in store.items.values() if i.incident_id == store.faults[-1].incident_id)
    assert (second.novelty, second.level) == (Novelty.REPEAT, Level.L2)  # 정의 지문 불일치


def test_undeclared_runbook_first_occurrence_without_saturation_stays_at_approval():
    refs = tuple(AlertRef(f"e{i}", "ERROR_RATIO", "usage-service", T0, 0.9, ROOT) for i in range(2))
    primary = FaultMember("incident:err", "g", T0, refs, uuid4(), ROOT)
    store, runner, probe, clock = (
        InMemoryRemediations([Fault(primary, (primary,), "REMEDIATE", "NEW_SIGNATURE")]),
        FakeRunner(setting="3"),
        FakeProbe({"ERROR_RATIO": {"usage-service": 1.0}}),
        Clock(),
    )
    loop, notices = make(store, runner, probe, clock, catalog=undeclared_catalog())
    assert loop.run() == []  # 포화 근거 대기
    clock.advance(91)
    loop.run()
    (item,) = store.items.values()
    assert (item.confidence, item.level, item.state) == (Confidence.STRONG, Level.L2, State.AWAITING_APPROVAL)
    assert runner.calls == [] and [n.requests_approval for n in notices] == [True]


def test_undeclared_http_runbook_first_occurrence_stays_at_approval():
    catalog = undeclared_catalog(
        check=None,
        action={"kind": "http", "endpoint": "svc", "method": "DELETE", "path": "/ops/drain"},
        rollback={"kind": "http", "endpoint": "svc", "method": "POST", "path": "/ops/restore"},
    )
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock, catalog=catalog)
    loop.run()
    (item,) = store.items.values()
    assert (item.level, item.state) == (Level.L2, State.AWAITING_APPROVAL)
    assert runner.calls == []


def test_explicit_approval_requirement_overrides_structure():
    store, runner, probe, clock = (
        InMemoryRemediations([fault("NEW_SIGNATURE")]),
        FakeRunner(setting="3"),
        FakeProbe(dict(ABNORMAL)),
        Clock(),
    )
    loop, _ = make(store, runner, probe, clock, catalog=undeclared_catalog(requires_approval=True))
    loop.run()
    (item,) = store.items.values()
    assert (item.level, item.state) == (Level.L2, State.AWAITING_APPROVAL)


def test_unspecified_requires_approval_parses_as_undeclared_and_fingerprint_differs():
    (undeclared,) = undeclared_catalog().runbooks
    (required,) = undeclared_catalog(requires_approval=True).runbooks
    (preapproved,) = undeclared_catalog(requires_approval=False).runbooks
    assert (undeclared.requires_approval, required.requires_approval, preapproved.requires_approval) == (
        None,
        True,
        False,
    )
    assert len({undeclared.fingerprint(), required.fingerprint(), preapproved.fingerprint()}) == 3
