"""monitoring 포트: 지표 범위 조회, 실시간 trace 구간, 감지·근거·분류 저장소."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from incident_intelligence.alert_processing.domain.alert import Alert
from incident_intelligence.evidence.domain.evidence import EventEvidence
from incident_intelligence.evidence.domain.trace import Span
from incident_intelligence.ingestion.domain.event import Event, ObservationRun
from incident_intelligence.monitoring.domain.detection import Sample, Signal
from incident_intelligence.monitoring.domain.triage import AutomationDecision


class MetricRangeSource(Protocol):
    def samples(self, signal: Signal, start: datetime, end: datetime, step: timedelta) -> list[Sample]:
        """[start, end] step 간격 평가 시각의 서비스별 표본. 조회 실패 = 예외 (구간 미소비, 다음 주기 재조회)."""
        ...


class TraceWindowSource(Protocol):
    def traces_between(self, start: datetime, end: datetime) -> list[list[Span]] | None:
        """진입 시각이 [start, end]인 trace별 span. trace 파일 부재면 None."""
        ...


@dataclass(frozen=True)
class Detection:
    """감시 Event 1건과 감지 기록 (근거 수집 입력)."""

    event: Event
    signal: Signal
    resource: str | None
    value: float
    series: str


@dataclass(frozen=True)
class IncidentSummary:
    incident_id: UUID
    group_key: str
    fingerprint: str
    root_cause: str | None
    detected_at: datetime
    alert_keys: tuple[str, ...]


@dataclass(frozen=True)
class DeferredGroup:
    group_key: str
    alert_keys: tuple[str, ...]


class DetectionStore(Protocol):
    def transaction(self) -> AbstractContextManager[object]: ...

    def save_run(self, run: ObservationRun) -> None: ...

    def record_detection(self, alert: Alert, decision: AutomationDecision) -> bool:
        """감시 Event·감지 감사 행 저장 (멱등). 이미 있으면 False."""
        ...


class LiveEvidenceStore(Protocol):
    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]: ...

    def add(self, evidences: Sequence[EventEvidence]) -> None:
        """Event 근거 추가 (이미 있으면 유지)."""
        ...

    def detections(self, event_ids: Sequence[UUID]) -> dict[UUID, Detection]:
        """감시자가 만든 Event만 (다른 출처 Event 제외)."""
        ...


class TriageStore(Protocol):
    def transaction(self) -> AbstractContextManager[object]: ...

    def undecided_incidents(self) -> list[IncidentSummary]:
        """분류 결정 없는 Incident (감지 시각 순)."""
        ...

    def undecided_deferred_groups(self) -> list[DeferredGroup]: ...

    def first_incident_with_signature(self, signature: str) -> UUID | None:
        """같은 원인 서명으로 결정된 가장 이른 Incident."""
        ...

    def add_decision(self, decision: AutomationDecision) -> bool:
        """같은 (단계, 대상) 결정이 이미 있으면 False."""
        ...
