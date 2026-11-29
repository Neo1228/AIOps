"""Investigation 실행 상태와 lease (P4-01, PROJECT.md §5.1 Incident 업무 상태와 분리, §15 Worker 강제 종료).

| 전이 | 조건 |
| --- | --- |
| PENDING → RUNNING | lease 획득 (시도 번호 + 1) |
| RUNNING → RUNNING | lease 갱신 (단계 기록마다) |
| RUNNING → COMPLETED | 근거 검증 통과 |
| RUNNING → DEFERRED | 근거 부족·상충 (판단 보류) |
| RUNNING → FAILED | 복구 불가 오류 (LLM 불가, 계획 출력 형식 오류 반복 등) |
| RUNNING → PENDING | lease 만료 (작업 복구, `investigations recover`) |

저장소는 같은 규칙을 조건부 갱신(현재 상태·lease 소유자 일치)으로 적용 → 동시 실행·만료 뒤 늦은 기록 차단.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Any
from uuid import UUID


class InvestigationStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    DEFERRED = "DEFERRED"
    FAILED = "FAILED"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_STATUSES

    def can_transition(self, target: "InvestigationStatus") -> bool:
        return target in TRANSITIONS.get(self, frozenset())


TERMINAL_STATUSES = frozenset(
    {InvestigationStatus.COMPLETED, InvestigationStatus.DEFERRED, InvestigationStatus.FAILED}
)
TRANSITIONS: Mapping[InvestigationStatus, frozenset[InvestigationStatus]] = MappingProxyType(
    {
        InvestigationStatus.PENDING: frozenset({InvestigationStatus.RUNNING}),
        InvestigationStatus.RUNNING: frozenset({InvestigationStatus.RUNNING, InvestigationStatus.PENDING})
        | TERMINAL_STATUSES,
    }
)


class InvestigationMode(StrEnum):
    """방식. 세 방식 모두 같은 프롬프트·맥락 입력(비교 교란 제거), 차이는 안전장치와 규칙 기반 후보만.

    - safe: 안전장치 Agent (스키마 검증·재요청, 근거 검증, 판단 보류, 조회 실패 공개) + 규칙 기반 후보(프롬프트·검증)
    - safe-nocand: safe에서 규칙 기반 후보만 제외 (프롬프트·검증) → 후보 효과 분리용 ablation
    - a0: 기준선 (안전장치 해제: 첫 LLM 응답 채택, 근거 ID·원인 검증 없음, 보류 없음, 조회 실패 미공개). 프롬프트는 safe와 같음
    """

    SAFE = "safe"
    SAFE_NOCAND = "safe-nocand"
    A0 = "a0"

    @property
    def safeguarded(self) -> bool:
        return self is not InvestigationMode.A0

    @property
    def uses_candidate(self) -> bool:
        return self is not InvestigationMode.SAFE_NOCAND


class InvalidTransitionError(ValueError):
    pass


@dataclass(frozen=True)
class Lease:
    owner: str
    expires_at: datetime

    def __post_init__(self) -> None:
        if not self.owner:
            raise ValueError("lease owner 필수")
        if self.expires_at.tzinfo is None:
            raise ValueError("expires_at은 시간대 포함 시각")

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at


@dataclass(frozen=True)
class Investigation:
    """Incident 1건의 분석 실행 1회. fault_profile = 분석 측 장애 주입 설정(복구 재실행에도 같은 설정 사용)."""

    investigation_id: UUID
    incident_id: UUID
    run_id: str
    incident_started_at: datetime
    mode: InvestigationMode
    label: str
    status: InvestigationStatus
    created_at: datetime
    updated_at: datetime
    attempt: int = 0
    lease: Lease | None = None
    fault_profile: Mapping[str, Any] | None = None
    decision: Mapping[str, Any] | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.label:
            raise ValueError("label 필수")
        if self.attempt < 0:
            raise ValueError("attempt는 0 이상")
        if (self.status is InvestigationStatus.RUNNING) != (self.lease is not None):
            raise ValueError("RUNNING만 lease 보유")
        if self.status.is_terminal != (self.decision is not None):
            raise ValueError("종료 상태(COMPLETED·DEFERRED·FAILED)만 결정 기록 보유")
        if self.status is not InvestigationStatus.PENDING and self.attempt == 0:
            raise ValueError("PENDING 밖 상태는 시도 1회 이상")

    def _to(self, target: InvestigationStatus) -> None:
        if not self.status.can_transition(target):
            raise InvalidTransitionError(f"{self.status} → {target} 전이 불가")

    def start(self, owner: str, now: datetime, ttl: timedelta) -> "Investigation":
        self._to(InvestigationStatus.RUNNING)
        if self.status is not InvestigationStatus.PENDING:
            raise InvalidTransitionError("lease 획득은 PENDING만")
        return replace(
            self,
            status=InvestigationStatus.RUNNING,
            attempt=self.attempt + 1,
            lease=Lease(owner, now + ttl),
            updated_at=now,
        )

    def renew(self, owner: str, now: datetime, ttl: timedelta) -> "Investigation":
        self._require_owner(owner, now)
        return replace(self, lease=Lease(owner, now + ttl), updated_at=now)

    def finish(
        self, owner: str, status: InvestigationStatus, decision: Mapping[str, Any], now: datetime
    ) -> "Investigation":
        if not status.is_terminal:
            raise InvalidTransitionError(f"{status}는 종료 상태 아님")
        self._require_owner(owner, now)
        self._to(status)
        return replace(self, status=status, lease=None, decision=dict(decision), updated_at=now)

    def release_expired(self, now: datetime) -> "Investigation":
        """lease 만료 → PENDING (작업 복구). 만료 전이면 거부."""
        self._to(InvestigationStatus.PENDING)
        assert self.lease is not None
        if not self.lease.is_expired(now):
            raise InvalidTransitionError("lease 만료 전 복구 불가")
        return replace(self, status=InvestigationStatus.PENDING, lease=None, updated_at=now)

    def _require_owner(self, owner: str, now: datetime) -> None:
        if self.status is not InvestigationStatus.RUNNING or self.lease is None:
            raise InvalidTransitionError(f"{self.status}: 실행 중 아님")
        if self.lease.owner != owner:
            raise InvalidTransitionError("lease 소유자 불일치")
        if self.lease.is_expired(now):
            raise InvalidTransitionError("lease 만료")


class StepKind(StrEnum):
    CONTEXT = "CONTEXT"  # Context Builder
    PLAN = "PLAN"  # Planner LLM 호출 1회 (재요청 포함 각 1행)
    TOOL = "TOOL"  # Tool Executor 호출 1회 (재시도 포함 1행)
    VALIDATE = "VALIDATE"  # Evidence Validator
    DECIDE = "DECIDE"  # Decision


class StepOutcome(StrEnum):
    OK = "OK"
    NOT_FOUND = "NOT_FOUND"  # 조회 성공, 대상 데이터 부재 (누락 근거)
    TIMEOUT = "TIMEOUT"  # 조회 실패: 호출 시간 상한 초과
    ERROR = "ERROR"  # 조회 실패: 도구 오류, LLM 불가
    REJECTED = "REJECTED"  # 권한 목록 밖 도구·인자 형식 위반 (미실행)
    INVALID = "INVALID"  # LLM 출력 형식(JSON Schema) 위반

    @property
    def is_lookup_failure(self) -> bool:
        return self in (StepOutcome.TIMEOUT, StepOutcome.ERROR, StepOutcome.REJECTED)


@dataclass(frozen=True)
class InvestigationStep:
    """단계 기록 1건 (감사 기록: 도구 호출·입력·결과, PROJECT.md §16)."""

    investigation_id: UUID
    attempt: int
    seq: int
    kind: StepKind
    outcome: StepOutcome
    recorded_at: datetime
    duration_ms: float
    tool: str | None = None
    input: Mapping[str, Any] = field(default_factory=dict)
    output: Any = None
    error: str | None = None
    llm_tokens: int = 0

    def __post_init__(self) -> None:
        if self.attempt < 1 or self.seq < 1:
            raise ValueError("attempt·seq는 1 이상")
        if self.duration_ms < 0 or self.llm_tokens < 0:
            raise ValueError("duration_ms·llm_tokens는 0 이상")
        if (self.kind is StepKind.TOOL) != (self.tool is not None):
            raise ValueError("TOOL 단계만 tool 보유")


@dataclass(frozen=True)
class StatusTransition:
    investigation_id: UUID
    from_status: InvestigationStatus | None
    to_status: InvestigationStatus
    reason: str
    occurred_at: datetime
