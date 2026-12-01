"""조치 1건의 상태 기계 (P8-02, ROADMAP Phase 8 상태도). 장애 1건(대표 Incident)당 조치 1건.

| 전이 | 조건 | 사람 개입 |
| --- | --- | --- |
| PROPOSED → EXECUTING | L3 | 없음 |
| PROPOSED → AWAITING_APPROVAL | L2 | 승인 요청 (승인·거절 = 개입 1건) |
| PROPOSED → PAGED | L0·L1 (runbook 없음, 근거 부족, runbook 등급) | 호출 1건 |
| AWAITING_APPROVAL → EXECUTING | 승인 (`remediation approve`) | (승인 1건) |
| AWAITING_APPROVAL → PAGED | 거절 (`remediation reject`) / 승인 시간 초과 | 거절: (거절 1건) / 시간 초과: 호출 1건 |
| EXECUTING → VERIFIED | 확인 대상 신호 전부 감지 임계 미만 | 없음 |
| EXECUTING → ROLLED_BACK → PAGED | 확인 시간 초과 + 되돌림 단계 있음 | 호출 1건 |
| EXECUTING → PAGED | 조치 호출 실패, 확인 시간 초과(되돌림 없음) | 호출 1건 |
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from incident_intelligence.remediation.domain.policy import Confidence, Novelty
from incident_intelligence.remediation.domain.runbook import Level


class State(StrEnum):
    PROPOSED = "PROPOSED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFIED = "VERIFIED"
    ROLLED_BACK = "ROLLED_BACK"
    PAGED = "PAGED"


class Reason(StrEnum):
    PROPOSED = "PROPOSED"
    AUTONOMOUS = "AUTONOMOUS"  # L3
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"  # L2
    NO_RUNBOOK = "NO_RUNBOOK"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    RUNBOOK_LEVEL = "RUNBOOK_LEVEL"  # runbook 등급 L0·L1
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    APPROVAL_TIMEOUT = "APPROVAL_TIMEOUT"
    ACTION_EXECUTED = "ACTION_EXECUTED"  # 상태 변화 없는 감사 기록 (EXECUTING → EXECUTING)
    ROLLBACK_EXECUTED = "ROLLBACK_EXECUTED"
    ACTION_FAILED = "ACTION_FAILED"
    SIGNALS_NORMAL = "SIGNALS_NORMAL"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


TRANSITIONS: Mapping[State, frozenset[State]] = {
    # PROPOSED → VERIFIED: 조치 없이 신호 정상 (자기 해소, 사람 호출 없이 확인 완료)
    State.PROPOSED: frozenset({State.AWAITING_APPROVAL, State.EXECUTING, State.VERIFIED, State.PAGED}),
    State.AWAITING_APPROVAL: frozenset({State.EXECUTING, State.PAGED}),
    State.EXECUTING: frozenset({State.VERIFIED, State.ROLLED_BACK, State.PAGED}),
    State.ROLLED_BACK: frozenset({State.PAGED}),
    State.VERIFIED: frozenset(),
    State.PAGED: frozenset(),
}
TERMINAL = frozenset({State.VERIFIED, State.PAGED})
# 사람 판단 전이 (승인 CLI): 개입 횟수 집계 기준
HUMAN_REASONS = frozenset({Reason.APPROVED, Reason.REJECTED})


class InvalidTransitionError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    """확인 대상 신호 1개: 감지 임계 미만 = 정상."""

    signal: str
    service: str
    threshold: float


@dataclass(frozen=True)
class Transition:
    remediation_id: UUID
    from_state: State | None
    to_state: State
    actor: str
    reason: Reason
    at: datetime
    detail: Mapping[str, Any] = field(default_factory=dict)

    @property
    def pages_human(self) -> bool:
        """사람 호출: PAGED 진입 (거절은 사람이 이미 판단 → 호출 아님)."""
        return self.to_state is State.PAGED and self.reason is not Reason.REJECTED

    @property
    def requests_approval(self) -> bool:
        return self.to_state is State.AWAITING_APPROVAL


@dataclass(frozen=True)
class Remediation:
    remediation_id: UUID
    incident_id: UUID
    signature: str | None
    root_service: str | None
    runbook: str | None
    runbook_level: Level | None
    level: Level
    confidence: Confidence
    novelty: Novelty
    state: State
    proposed_at: datetime
    targets: tuple[Target, ...] = ()
    reason: Reason = Reason.PROPOSED
    approval_deadline: datetime | None = None
    started_at: datetime | None = None
    verify_deadline: datetime | None = None
    finished_at: datetime | None = None
    saved: Mapping[str, str] = field(default_factory=dict)
    runbook_fingerprint: str | None = None  # 조치 시점 runbook 정의 지문 (V0013)

    def __post_init__(self) -> None:
        if (self.runbook is None) != (self.runbook_level is None):
            raise ValueError("runbook과 runbook_level은 함께 지정")
        if self.level >= Level.L2 and self.runbook is None:
            raise ValueError("L2·L3는 runbook 필수")
        if (self.state in TERMINAL) != (self.finished_at is not None):
            raise ValueError("종료 상태만 finished_at")

    def to(
        self,
        state: State,
        actor: str,
        reason: Reason,
        at: datetime,
        detail: Mapping[str, Any] | None = None,
        **changes: Any,
    ) -> tuple["Remediation", Transition]:
        if state not in TRANSITIONS[self.state]:
            raise InvalidTransitionError(f"{self.state} → {state} 불가")
        updated = replace(
            self,
            state=state,
            reason=reason,
            finished_at=at if state in TERMINAL else None,
            **changes,
        )
        return updated, Transition(
            self.remediation_id, self.state, state, actor, reason, at, dict(detail or {})
        )

    def note(self, actor: str, reason: Reason, at: datetime, detail: Mapping[str, Any]) -> Transition:
        """상태 변화 없는 감사 기록 (조치 실행 결과 등)."""
        return Transition(self.remediation_id, self.state, self.state, actor, reason, at, dict(detail))


def initial_state(level: Level) -> State:
    if level is Level.L3:
        return State.EXECUTING
    if level is Level.L2:
        return State.AWAITING_APPROVAL
    return State.PAGED


def proposal_reason(level: Level, runbook_level: Level | None, confidence: Confidence) -> Reason:
    if level is Level.L3:
        return Reason.AUTONOMOUS
    if level is Level.L2:
        return Reason.APPROVAL_REQUIRED
    if runbook_level is None:
        return Reason.NO_RUNBOOK
    if confidence is Confidence.INSUFFICIENT:
        return Reason.INSUFFICIENT_EVIDENCE
    return Reason.RUNBOOK_LEVEL
