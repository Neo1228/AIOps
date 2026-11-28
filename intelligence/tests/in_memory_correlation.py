"""테스트 대역 (naming-reference §9): Incident·판정 저장소의 메모리 구현. PostgreSQL 어댑터와 같은 의미."""

import copy
import re
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.application.ports import (
    ConcurrentStatusChangeError,
    JudgedEvent,
    TextMatch,
)
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.correlation.domain.judgment import Decision, Judgment
from incident_intelligence.ingestion.domain.event import Event


@dataclass
class StatusChange:
    incident_id: UUID
    from_status: IncidentStatus | None
    to_status: IncidentStatus
    reason: str
    occurred_at: datetime


@dataclass
class InMemoryIncidentRepository:
    """`find_past_incident` 포함: PostgreSQL 정확 일치 검색과 같은 조건."""

    incidents: dict[UUID, Incident] = field(default_factory=dict)
    history: list[StatusChange] = field(default_factory=list)

    def add(self, incident: Incident, reason: str) -> None:
        self.incidents[incident.incident_id] = copy.copy(incident)
        self.history.append(
            StatusChange(incident.incident_id, None, incident.status, reason, incident.detected_at)
        )

    def record_transition(
        self, incident: Incident, from_status: IncidentStatus, reason: str, occurred_at: datetime
    ) -> None:
        stored = self.incidents[incident.incident_id]
        if stored.status is not from_status:
            raise ConcurrentStatusChangeError(str(incident.incident_id))
        self.incidents[incident.incident_id] = copy.copy(incident)
        self.history.append(
            StatusChange(incident.incident_id, from_status, incident.status, reason, occurred_at)
        )

    def delete_method(self, method: FingerprintMethod) -> int:
        doomed = [key for key, incident in self.incidents.items() if incident.method is method]
        for key in doomed:
            del self.incidents[key]
        return len(doomed)

    def find_past_incident(self, method: FingerprintMethod, fingerprint: str) -> Incident | None:
        candidates = [
            incident
            for incident in self.incidents.values()
            if incident.method is method
            and incident.fingerprint == fingerprint
            and incident.status is IncidentStatus.RESOLVED
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda incident: (incident.resolved_at, incident.detected_at))


class InMemoryJudgmentRepository:
    def __init__(self, events: InMemoryEventRepository) -> None:
        self._events = events
        self.judgments: dict[UUID, Judgment] = {}

    def add(self, judgment: Judgment) -> None:
        if any(
            existing.event_id == judgment.event_id and existing.method is judgment.method
            for existing in self.judgments.values()
        ):
            raise ValueError("judgment_event_method_unique")
        self.judgments[judgment.judgment_id] = judgment

    def judged_run_ids(self, method: FingerprintMethod) -> set[str]:
        return {self._event(j.event_id).run_id for j in self.judgments.values() if j.method is method}

    def delete_method(self, method: FingerprintMethod) -> int:
        doomed = [key for key, judgment in self.judgments.items() if judgment.method is method]
        for key in doomed:
            del self.judgments[key]
        return len(doomed)

    def list_judged_events(
        self, method: FingerprintMethod, decisions: frozenset[Decision] | None = None
    ) -> list[JudgedEvent]:
        selected = [
            self._joined(judgment)
            for judgment in self.judgments.values()
            if judgment.method is method and (not decisions or judgment.decision in decisions)
        ]
        return sorted(
            selected,
            key=lambda judged: (
                self._events.runs[judged.run_id].started_at,
                judged.observed_at,
                judged.source,
            ),
        )

    def find_judged_event(self, judgment_id: UUID) -> JudgedEvent | None:
        judgment = self.judgments.get(judgment_id)
        return self._joined(judgment) if judgment else None

    def find_first_event_of_incident(self, incident_id: UUID) -> JudgedEvent | None:
        for judgment in self.judgments.values():
            if judgment.incident_id == incident_id and judgment.decision.is_reviewable:
                return self._joined(judgment)
        return None

    def _event(self, event_id: UUID) -> Event:
        return next(event for event in self._events.events.values() if event.event_id == event_id)

    def _joined(self, judgment: Judgment) -> JudgedEvent:
        event = self._event(judgment.event_id)
        return JudgedEvent(
            judgment_id=judgment.judgment_id,
            event_id=event.event_id,
            run_id=event.run_id,
            source=event.source,
            observed_at=event.observed_at,
            service=event.service,
            error_code=event.error_code,
            category=event.category,
            message=event.message,
            method=judgment.method,
            fingerprint=judgment.fingerprint,
            incident_id=judgment.incident_id,
            decision=judgment.decision,
            repeat_of=judgment.repeat_of,
            processing_ms=judgment.processing_ms,
            llm_tokens=judgment.llm_tokens,
            evidence=judgment.evidence,
            match_score=judgment.match_score,
        )


class InMemoryTextIncidentMatcher:
    """전문 검색 대역: 점수 = 공통 고유 단어 수 / 질의 고유 단어 수. RESOLVED Incident만 대상 (PostgreSQL과 같은 조건)."""

    def __init__(self, incidents: InMemoryIncidentRepository) -> None:
        self._incidents = incidents
        self.documents: dict[UUID, str] = {}

    def index(self, incident: Incident, document: str) -> None:
        self.documents[incident.incident_id] = document

    def find_most_similar(self, method: FingerprintMethod, document: str) -> TextMatch | None:
        query = _words(document)
        scored = [
            (len(query & _words(self.documents[incident.incident_id])) / len(query), incident)
            for incident in self._incidents.incidents.values()
            if incident.method is method
            and incident.status is IncidentStatus.RESOLVED
            and incident.incident_id in self.documents
            and query
        ]
        scored = [(score, incident) for score, incident in scored if score > 0]
        if not scored:
            return None
        score, incident = max(scored, key=lambda item: (item[0], item[1].resolved_at, item[1].detected_at))
        return TextMatch(incident, score)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))
