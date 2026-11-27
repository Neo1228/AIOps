from datetime import datetime
from typing import Protocol

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus


class ConcurrentStatusChangeError(Exception):
    """조건부 상태 갱신 대상 0행: 다른 실행이 먼저 상태 변경."""


class IncidentRepository(Protocol):
    def add(self, incident: Incident, reason: str) -> None:
        """새 Incident와 최초 상태 이력(None → DETECTED) 저장."""
        ...

    def record_transition(
        self, incident: Incident, from_status: IncidentStatus, reason: str, occurred_at: datetime
    ) -> None:
        """`status = from_status`인 행만 갱신하고 이력 추가. 0행이면 ConcurrentStatusChangeError."""
        ...

    def delete_method(self, method: FingerprintMethod) -> int:
        """지문 방식 1개의 Incident 전체 삭제 (재분류용). 삭제 건수 반환."""
        ...
