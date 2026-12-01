"""remediation 포트: 조치 저장소, 조치 실행기(대상 시스템 관리 인터페이스), 신호 확인."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from incident_intelligence.monitoring.domain.fault_correlation import Fault
from incident_intelligence.remediation.domain.remediation import Remediation, State, Transition
from incident_intelligence.remediation.domain.runbook import Check, Step


@dataclass(frozen=True)
class StepResult:
    ok: bool
    detail: str
    saved: Mapping[str, str] = field(default_factory=dict)  # 되돌림 입력 (조치 전 값)


class ActionRunner(Protocol):
    def run(self, step: Step, saved: Mapping[str, str]) -> StepResult:
        """단계 1건 실행. 호출 실패는 예외 대신 ok=False."""
        ...

    def check(self, check: Check) -> bool:
        """적용 조건 충족 여부. 조회 실패 = 예외."""
        ...


class SignalProbe(Protocol):
    def current(self, signal: str) -> Mapping[str, float]:
        """신호의 현재 서비스별 값 (최근 구간 집계). 조회 실패 = 예외."""
        ...


class RemediationStore(Protocol):
    def transaction(self) -> AbstractContextManager[object]: ...

    def handed_off_faults(self) -> list[Fault]:
        """REMEDIATE로 인계됐고 조치 기록 없는 장애 (구성원 포함)."""
        ...

    def add(self, remediation: Remediation, transitions: Sequence[Transition]) -> bool:
        """같은 장애 조치가 이미 있으면 False (저장 없음)."""
        ...

    def update(self, remediation: Remediation, transition: Transition, expected: State) -> bool:
        """현재 상태 = expected일 때만 갱신 + 전이 기록 (승인 CLI·Worker 경합). 실패 = False."""
        ...

    def claim_start(self, remediation: Remediation) -> bool:
        """조치 실행 선점 (최대 1회 실행): EXECUTING·started_at 없음일 때만 started_at·verify_deadline 기록."""
        ...

    def save_rollback_input(self, remediation_id: UUID, saved: Mapping[str, str]) -> None:
        """조치가 보관한 되돌림 입력 (조치 전 값) 기록."""
        ...

    def active(self) -> list[Remediation]:
        """AWAITING_APPROVAL·EXECUTING 조치."""
        ...

    def get(self, remediation_id: UUID) -> Remediation | None: ...

    def signature_seen(self, signature: str, exclude_incident: UUID) -> bool:
        """같은 원인 서명의 다른 장애 존재 (조치 기록 또는 분류 결정)."""
        ...

    def runbook_latest(self, name: str, signature: str) -> tuple[str, str | None] | None:
        """같은 서명·runbook의 가장 최근 실행 (상태, 정의 지문). 이력 없음 = None."""
        ...
