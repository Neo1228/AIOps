"""그룹 분석 1회의 저장 기록: 분석, a7 지문 Incident, 알림 판정."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from incident_intelligence.alert_processing.domain.alert import AnalysisKind, AnalysisMode
from incident_intelligence.correlation.domain.judgment import Decision


@dataclass(frozen=True)
class GroupAnalysis:
    analysis_id: UUID
    group_key: str
    mode: AnalysisMode
    kind: AnalysisKind
    attempt: int
    member_count: int
    judged_count: int
    primary_candidate: str | None
    processing_ms: float
    started_at: datetime
    finished_at: datetime
    trigger_alert_key: str | None = None
    worker: str | None = None

    def __post_init__(self) -> None:
        if self.attempt < 1:
            raise ValueError("attempt는 1 이상")
        if self.mode is AnalysisMode.SYNC and self.trigger_alert_key is None:
            raise ValueError("SYNC 분석은 trigger_alert_key 필수")


@dataclass(frozen=True)
class AlertIncident:
    incident_id: UUID
    group_key: str
    fingerprint: str
    analysis_id: UUID
    detected_at: datetime
    repeat_of: UUID | None = None


@dataclass(frozen=True)
class AlertJudgment:
    alert_key: str
    analysis_id: UUID
    fingerprint: str
    decision: Decision
    incident_id: UUID | None
    root_cause: str | None
    judged_at: datetime

    def __post_init__(self) -> None:
        if self.decision.creates_no_incident != (self.incident_id is None):
            raise ValueError("IGNORED·DEFERRED만 incident_id 없음")
