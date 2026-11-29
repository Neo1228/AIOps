"""Investigation 결과 (공유 계약 investigation-export.v1: 한 줄 = Investigation 1건)와 채점 판정 규칙.

공개 필요(근거 손실) = 주입기 기록 중 효과가 `lookup_failed`(재시도 후에도 조회 실패) 또는 `evidence_dropped`(trace 근거
제거)인 주입 존재. 공개 = `lookup_failures` 또는 `missing_evidence` 비어 있지 않음 (PROJECT.md §15: 조회 실패·누락 근거 명시).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

EVIDENCE_LOSS_EFFECTS = frozenset({"lookup_failed", "evidence_dropped"})
TERMINAL_STATUSES = frozenset({"COMPLETED", "DEFERRED", "FAILED"})
STATUSES = frozenset({"PENDING", "RUNNING"}) | TERMINAL_STATUSES
MODES = frozenset({"safe", "safe-nocand", "a0"})  # safe-nocand = 규칙 기반 후보 제외 ablation


class InvestigationError(ValueError):
    pass


@dataclass(frozen=True)
class InjectedFault:
    kind: str
    target: str
    effect: str


@dataclass(frozen=True)
class InvestigationResult:
    investigation_id: str
    incident_id: str
    run_id: str
    incident_started_at: datetime
    label: str
    mode: str
    fault_profile: str | None
    status: str
    root_cause_service: str | None
    lookup_failures: int
    missing_evidence: int
    injected_faults: tuple[InjectedFault, ...]
    lease_recoveries: int
    llm_tokens: int
    duration_ms: float | None

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise InvestigationError(f"{self.investigation_id}: unknown status {self.status!r}")
        if self.mode not in MODES:
            raise InvestigationError(f"{self.investigation_id}: unknown mode {self.mode!r}")
        if (self.status == "COMPLETED") != (self.root_cause_service is not None):
            raise InvestigationError(f"{self.investigation_id}: root_cause must be set exactly for COMPLETED")
        if self.llm_tokens < 0 or self.lease_recoveries < 0:
            raise InvestigationError(f"{self.investigation_id}: counts must be >= 0")

    @property
    def group(self) -> str:
        """집계 단위: 방식 / 장애 주입 설정."""
        return f"{self.mode}/{self.fault_profile or 'none'}"

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    @property
    def needs_disclosure(self) -> bool:
        return any(fault.effect in EVIDENCE_LOSS_EFFECTS for fault in self.injected_faults)

    @property
    def disclosed(self) -> bool:
        return self.lookup_failures > 0 or self.missing_evidence > 0
