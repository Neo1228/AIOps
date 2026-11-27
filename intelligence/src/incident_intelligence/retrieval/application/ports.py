from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident
from incident_intelligence.ingestion.domain.event import ErrorCategory
from incident_intelligence.retrieval.domain.judgment import Decision, Judgment


class IncidentMatcher(Protocol):
    """과거 Incident 검색 전략 (design-conventions §3.3(c), A1~A8 비교 대상)."""

    def find_past_incident(self, method: FingerprintMethod, fingerprint: str) -> Incident | None:
        """같은 지문의 종료된(RESOLVED) 과거 Incident 중 가장 최근 1건. 없으면 None."""
        ...


@dataclass(frozen=True)
class JudgedEvent:
    """판정과 원본 Event 필드 결합 (내보내기·검토 표시용)."""

    judgment_id: UUID
    event_id: UUID
    run_id: str
    source: str
    observed_at: datetime
    service: str
    error_code: str | None
    category: ErrorCategory | None
    message: str
    method: FingerprintMethod
    fingerprint: str
    incident_id: UUID | None
    decision: Decision
    repeat_of: UUID | None
    processing_ms: float
    llm_tokens: int


class JudgmentRepository(Protocol):
    def add(self, judgment: Judgment) -> None: ...

    def judged_run_ids(self, method: FingerprintMethod) -> set[str]: ...

    def delete_method(self, method: FingerprintMethod) -> int:
        """지문 방식 1개의 판정 전체 삭제. 검토 기록이 있는 판정은 저장소가 거부(외래 키)."""
        ...

    def list_judged_events(
        self, method: FingerprintMethod, decisions: frozenset[Decision] | None = None
    ) -> list[JudgedEvent]:
        """run 시작 시각, Event 시각, source 오름차순."""
        ...

    def find_judged_event(self, judgment_id: UUID) -> JudgedEvent | None: ...

    def find_first_event_of_incident(self, incident_id: UUID) -> JudgedEvent | None:
        """Incident를 만든 판정(NEW·REPEAT)의 Event."""
        ...
