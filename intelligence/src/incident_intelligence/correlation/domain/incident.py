"""Incident: 업무상 장애 처리 단위 (PROJECT.md §5.1). 분석 실행 상태(Investigation)와 별개."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod


class IncidentStatus(StrEnum):
    """DETECTED → INVESTIGATING → UNDER_REVIEW → CONFIRMED → MITIGATED → RESOLVED.

    종료 상태 RESOLVED 외 모든 상태에서 RESOLVED 직행 허용 (조사 전 자연 회복 포함).
    """

    DETECTED = "DETECTED"
    INVESTIGATING = "INVESTIGATING"
    UNDER_REVIEW = "UNDER_REVIEW"
    CONFIRMED = "CONFIRMED"
    MITIGATED = "MITIGATED"
    RESOLVED = "RESOLVED"

    def allowed_next(self) -> frozenset["IncidentStatus"]:
        return _ALLOWED_NEXT[self]

    @property
    def is_terminal(self) -> bool:
        return not self.allowed_next()


_ALLOWED_NEXT: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.DETECTED: frozenset({IncidentStatus.INVESTIGATING, IncidentStatus.RESOLVED}),
    IncidentStatus.INVESTIGATING: frozenset({IncidentStatus.UNDER_REVIEW, IncidentStatus.RESOLVED}),
    IncidentStatus.UNDER_REVIEW: frozenset({IncidentStatus.CONFIRMED, IncidentStatus.RESOLVED}),
    IncidentStatus.CONFIRMED: frozenset({IncidentStatus.MITIGATED, IncidentStatus.RESOLVED}),
    IncidentStatus.MITIGATED: frozenset({IncidentStatus.RESOLVED}),
    IncidentStatus.RESOLVED: frozenset(),
}


class IllegalStatusTransitionError(Exception):
    def __init__(self, incident_id: UUID, from_status: IncidentStatus, to_status: IncidentStatus) -> None:
        super().__init__(f"Incident {incident_id}: {from_status} → {to_status} 전이 불가")
        self.incident_id = incident_id
        self.from_status = from_status
        self.to_status = to_status


@dataclass
class Incident:
    """같은 지문 방식(method)·지문의 오류 Event 묶음. repeat_of = 같은 지문의 종료된 과거 Incident."""

    incident_id: UUID
    method: FingerprintMethod
    fingerprint: str
    run_id: str
    status: IncidentStatus
    detected_at: datetime
    resolved_at: datetime | None = None
    repeat_of: UUID | None = None

    @classmethod
    def detect(
        cls,
        incident_id: UUID,
        method: FingerprintMethod,
        fingerprint: str,
        run_id: str,
        detected_at: datetime,
        repeat_of: UUID | None = None,
    ) -> "Incident":
        return cls(
            incident_id, method, fingerprint, run_id, IncidentStatus.DETECTED, detected_at, None, repeat_of
        )

    def start_investigation(self) -> None:
        self._move_to(IncidentStatus.INVESTIGATING)

    def request_review(self) -> None:
        self._move_to(IncidentStatus.UNDER_REVIEW)

    def confirm(self) -> None:
        self._move_to(IncidentStatus.CONFIRMED)

    def mitigate(self) -> None:
        self._move_to(IncidentStatus.MITIGATED)

    def resolve(self, resolved_at: datetime) -> None:
        self._move_to(IncidentStatus.RESOLVED)
        self.resolved_at = resolved_at

    def _move_to(self, to_status: IncidentStatus) -> None:
        if to_status not in self.status.allowed_next():
            raise IllegalStatusTransitionError(self.incident_id, self.status, to_status)
        self.status = to_status
