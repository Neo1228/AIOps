"""correlation 포트: Incident·판정 저장소와 과거 Incident 검색 전략.

IncidentMatcher는 소비 측(ClassifyEvents) 소유 포트. 구현(검색 전략 A1~A8)은 `retrieval/adapters/`.
retrieval이 correlation 도메인(Incident)을 쓰므로 포트를 retrieval에 두면 기능 간 순환 발생.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.correlation.domain.judgment import Decision, Judgment, JudgmentEvidence
from incident_intelligence.ingestion.domain.event import ErrorCategory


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


class IncidentMatcher(Protocol):
    """과거 Incident 검색 전략 (design-conventions §3.3(c), A1~A8 비교 대상)."""

    def find_past_incident(self, method: FingerprintMethod, fingerprint: str) -> Incident | None:
        """같은 지문의 종료된(RESOLVED) 과거 Incident 중 가장 최근 1건. 없으면 None."""
        ...


@dataclass(frozen=True)
class TextMatch:
    """전문 검색 1순위 과거 Incident와 점수 (PostgreSQL `ts_rank_cd`)."""

    incident: Incident
    score: float


class IncidentTextMatcher(Protocol):
    """Incident 문서 전문 검색 전략 (A4, design-conventions §3.3(c)). 구현은 `retrieval/adapters/`."""

    def index(self, incident: Incident, document: str) -> None:
        """Incident 문서 저장 (검색 대상 등록)."""
        ...

    def find_most_similar(self, method: FingerprintMethod, document: str) -> TextMatch | None:
        """같은 방식의 종료된(RESOLVED) 과거 Incident 중 문서 점수 최고 1건. 공통 단어 없으면 None."""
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
    evidence: JudgmentEvidence | None = None
    match_score: float | None = None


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
