"""Incident 조회 값 객체와 처리 결과 분류 규칙 (ADR-0069).

DB 행에서 처리 결과(outcome)와 근거 구간을 계산한다. LLM·추정 없음, 같은 행 = 같은 결과 (R5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

EVIDENCE_MARGIN = timedelta(minutes=5)
EVIDENCE_MAX_SPAN = timedelta(hours=24)


class IncidentOutcome(StrEnum):
    AUTO_REMEDIATED = "AUTO_REMEDIATED"
    REMEDIATED_WITH_APPROVAL = "REMEDIATED_WITH_APPROVAL"
    HUMAN_REQUIRED = "HUMAN_REQUIRED"
    AUTO_CLOSED = "AUTO_CLOSED"
    CORRELATED = "CORRELATED"
    IN_PROGRESS = "IN_PROGRESS"
    UNTRIAGED = "UNTRIAGED"


@dataclass(frozen=True)
class TriageDecision:
    action: str
    reason: str
    correlated_to: UUID | None = None
    root_cause: str | None = None


@dataclass(frozen=True)
class RemediationSummary:
    remediation_id: UUID
    runbook: str | None
    level: int
    state: str
    confidence: str
    novelty: str
    reason: str | None
    root_service: str | None
    proposed_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class EvidenceWindow:
    start: datetime
    end: datetime


@dataclass(frozen=True)
class IncidentRecord:
    """Incident 1건과 조치·분류 요약. 목록·상세 공용."""

    incident_id: UUID
    group_key: str
    detected_at: datetime
    first_alert_at: datetime | None
    alert_count: int
    repeat_of: UUID | None
    triage: TriageDecision | None
    remediation: RemediationSummary | None
    judged_root_cause: str | None
    human_interventions: int
    rollbacks: int

    @property
    def outcome(self) -> IncidentOutcome:
        return classify(self)

    @property
    def root_cause(self) -> str | None:
        if self.triage is not None and self.triage.root_cause:
            return self.triage.root_cause
        return self.judged_root_cause

    @property
    def root_service(self) -> str | None:
        return self.remediation.root_service if self.remediation is not None else None

    @property
    def window(self) -> EvidenceWindow | None:
        return evidence_window(self)


@dataclass(frozen=True)
class TimelineEntry:
    at: datetime
    kind: str
    name: str
    actor: str
    human: bool = False
    service: str | None = None
    reason: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


def classify(record: IncidentRecord) -> IncidentOutcome:
    """조치 상태 우선, 없으면 TRIAGE 결정. KPI `auto_verified`(level 3 · VERIFIED)와 같은 기준."""
    remediation = record.remediation
    if remediation is not None:
        if remediation.state == "VERIFIED":
            if remediation.level == 3:
                return IncidentOutcome.AUTO_REMEDIATED
            return IncidentOutcome.REMEDIATED_WITH_APPROVAL
        if remediation.state in {"PAGED", "AWAITING_APPROVAL"}:
            return IncidentOutcome.HUMAN_REQUIRED
        return IncidentOutcome.IN_PROGRESS
    triage = record.triage
    if triage is None:
        return IncidentOutcome.UNTRIAGED
    match triage.action:
        case "PAGE":
            return IncidentOutcome.HUMAN_REQUIRED
        case "AUTO_CLOSE":
            return IncidentOutcome.AUTO_CLOSED
        case "CORRELATE":
            return IncidentOutcome.CORRELATED
        case "REMEDIATE":
            return IncidentOutcome.IN_PROGRESS
    return IncidentOutcome.UNTRIAGED


def evidence_window(record: IncidentRecord) -> EvidenceWindow | None:
    """첫 알림 5분 전 ~ 조치 종료(없으면 감지) 5분 후. 24시간 초과 시 끝 기준으로 절단."""
    if record.first_alert_at is None:
        return None
    finished = record.remediation.finished_at if record.remediation is not None else None
    end = max(finished or record.detected_at, record.detected_at, record.first_alert_at) + EVIDENCE_MARGIN
    start = record.first_alert_at - EVIDENCE_MARGIN
    if end - start > EVIDENCE_MAX_SPAN:
        start = end - EVIDENCE_MAX_SPAN
    return EvidenceWindow(start=start, end=end)
