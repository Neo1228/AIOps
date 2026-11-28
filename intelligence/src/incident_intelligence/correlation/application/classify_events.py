"""오류 Event의 반복 판정 (P1-04).

판정 규칙 (Phase 1 단순화: run 경계 = 장애 종료 근사):

| 조건 | 판정 | Incident |
| --- | --- | --- |
| 정책 거절(category POLICY_REJECTION) | IGNORED | 미생성 |
| 근거 사용 방식(a7)에서 원인 후보 없음 (Event 근거 NONE·미수집) | DEFERRED (판단 보류) | 미생성 |
| 같은 run의 진행 중 Incident와 같은 지문 | ATTACHED | 기존 Incident |
| 종료된 과거 Incident와 같은 지문 | REPEAT | 새 Incident + repeat_of |
| 그 밖 | NEW | 새 Incident |

run 처리 순서: 시작 시각 오름차순. run 1개 처리 후 그 run의 Incident 전부 RESOLVED.
a7: 판정 전 `collect-evidence`로 Event 근거 수집 필수(미수집 run이 있으면 EvidenceNotCollectedError).
처리 시간 = 판정 시간 + Event 근거 수집 시간(evidence processing_ms).
"""

import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from incident_intelligence.correlation.application.ports import (
    IncidentMatcher,
    IncidentRepository,
    JudgmentRepository,
)
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod, fingerprint
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.correlation.domain.judgment import (
    Decision,
    EvidenceRef,
    Judgment,
    JudgmentEvidence,
)
from incident_intelligence.evidence.application.ports import EvidenceRepository
from incident_intelligence.evidence.domain.evidence import EventEvidence
from incident_intelligence.ingestion.application.ports import EventRepository
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event, ObservationRun

DETECTED_REASON = "first error event of fingerprint"
RUN_ENDED_REASON = "observation run ended"


class RunOrderError(Exception):
    """이미 판정한 run보다 먼저 시작한 run의 미판정 Event 존재 (시간순 처리 위반)."""


class EvidenceNotCollectedError(ValueError):
    """근거 사용 방식의 판정 대상 run에 Event 근거 미수집."""


@dataclass
class ClassificationReport:
    method: FingerprintMethod
    runs: list[str] = field(default_factory=list)
    decisions: dict[Decision, int] = field(default_factory=lambda: dict.fromkeys(Decision, 0))
    incidents: int = 0


class ClassifyEvents:
    def __init__(
        self,
        events: EventRepository,
        incidents: IncidentRepository,
        matcher: IncidentMatcher,
        judgments: JudgmentRepository,
        transaction: Callable[[], AbstractContextManager[object]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
        new_id: Callable[[], UUID] = uuid4,
        evidence: EvidenceRepository | None = None,
    ) -> None:
        self._events = events
        self._incidents = incidents
        self._matcher = matcher
        self._judgments = judgments
        self._transaction = transaction
        self._clock = clock
        self._timer = timer
        self._new_id = new_id
        self._evidence = evidence

    def reset(self, method: FingerprintMethod) -> None:
        """지문 방식 1개의 판정·Incident 삭제. 검토 기록이 있으면 저장소가 거부 (사람 기록 보존)."""
        with self._transaction():
            self._judgments.delete_method(method)
            self._incidents.delete_method(method)

    def execute(self, method: FingerprintMethod) -> ClassificationReport:
        report = ClassificationReport(method)
        runs = self._events.list_runs()
        judged = self._judgments.judged_run_ids(method)
        pending = [run for run in runs if run.run_id not in judged]
        if judged and pending:
            latest_judged = max(run.started_at for run in runs if run.run_id in judged)
            early = [run.run_id for run in pending if run.started_at < latest_judged]
            if early:
                raise RunOrderError(
                    f"{method}: 판정 완료 run보다 먼저 시작한 미판정 run {early}. classify --reset 필요"
                )
        if method.uses_evidence:
            self._require_evidence(method, [run.run_id for run in pending])
        for run in pending:
            with self._transaction():
                self._classify_run(method, run, report)
            report.runs.append(run.run_id)
        return report

    def _classify_run(
        self, method: FingerprintMethod, run: ObservationRun, report: ClassificationReport
    ) -> None:
        open_incidents: dict[str, Incident] = {}
        last_observed: datetime | None = None
        evidences = self._evidence.list_run(run.run_id) if method.uses_evidence and self._evidence else {}
        for event in self._events.list_events(run.run_id):
            started = self._timer()
            evidence = evidences.get(event.event_id) if method.uses_evidence else None
            judgment = self._judge(method, event, open_incidents, started, evidence)
            self._judgments.add(judgment)
            report.decisions[judgment.decision] += 1
            last_observed = event.observed_at
        candidates = [moment for moment in (run.ended_at, last_observed) if moment is not None]
        resolved_at = max(candidates) if candidates else run.started_at
        for incident in open_incidents.values():
            incident.resolve(resolved_at)
            self._incidents.record_transition(
                incident, IncidentStatus.DETECTED, RUN_ENDED_REASON, resolved_at
            )
        report.incidents += len(open_incidents)

    def _require_evidence(self, method: FingerprintMethod, run_ids: list[str]) -> None:
        if self._evidence is None:
            raise EvidenceNotCollectedError(f"{method}: Event 근거 저장소 미지정")
        collected = self._evidence.collected_run_ids()
        missing = [
            run_id for run_id in run_ids if run_id not in collected and self._events.list_events(run_id)
        ]
        if missing:
            raise EvidenceNotCollectedError(
                f"{method}: Event 근거 미수집 run {missing}. collect-evidence 선행 필요"
            )

    def _judge(
        self,
        method: FingerprintMethod,
        event: Event,
        open_incidents: dict[str, Incident],
        started: float,
        evidence: EventEvidence | None = None,
    ) -> Judgment:
        summary: JudgmentEvidence | None = None
        evidence_ms = 0.0
        if method.uses_evidence:
            candidate = evidence.candidate if evidence is not None else None
            summary = JudgmentEvidence(candidate, EvidenceRef.of(evidence))
            evidence_ms = evidence.processing_ms if evidence is not None else 0.0
        value = fingerprint(event, method, summary.candidate if summary else None)
        incident_id: UUID | None = None
        repeat_of: UUID | None = None
        if event.category is ErrorCategory.POLICY_REJECTION:
            decision = Decision.IGNORED
        elif summary is not None and summary.candidate is None:
            decision = Decision.DEFERRED
        elif value in open_incidents:
            decision = Decision.ATTACHED
            incident_id = open_incidents[value].incident_id
        else:
            past = self._matcher.find_past_incident(method, value)
            repeat_of = past.incident_id if past else None
            incident = Incident.detect(
                self._new_id(), method, value, event.run_id, event.observed_at, repeat_of
            )
            self._incidents.add(incident, DETECTED_REASON)
            open_incidents[value] = incident
            incident_id = incident.incident_id
            decision = Decision.REPEAT if past else Decision.NEW
        return Judgment(
            judgment_id=self._new_id(),
            event_id=event.event_id,
            method=method,
            fingerprint=value,
            decision=decision,
            incident_id=incident_id,
            repeat_of=repeat_of,
            processing_ms=max(0.0, (self._timer() - started) * 1000.0) + evidence_ms,
            judged_at=self._clock(),
            evidence=summary,
        )
