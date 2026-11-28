"""오류 Event의 반복 판정 (P1-04).

판정 규칙 (Phase 1 단순화: run 경계 = 장애 종료 근사):

| 조건 | 판정 | Incident |
| --- | --- | --- |
| 정책 거절(category POLICY_REJECTION) | IGNORED | 미생성 |
| 근거 사용 방식(a7)에서 원인 후보 없음 (Event 근거 NONE·미수집, Incident 단위 근거 충돌) | DEFERRED (판단 보류) | 미생성 |
| 같은 run의 진행 중 Incident와 같은 지문 | ATTACHED | 기존 Incident |
| 종료된 과거 Incident와 같은 지문 | REPEAT | 새 Incident + repeat_of |
| 그 밖 | NEW | 새 Incident |

run 처리 순서: 시작 시각 오름차순. run 1개 처리 후 그 run의 Incident 전부 RESOLVED.
a4: 실행 안 묶기는 a2 지문과 같고, Incident 생성 판정(NEW·REPEAT)만 실행 전체를 본 뒤 결정 (run 경계 = 장애 종료 근사라
Incident 시간 범위 = 실행 안 첫~마지막 Event). Incident 문서(`incident_document`)로 종료된 과거 Incident 전문 검색,
1순위 점수 ≥ `text_min_score`이면 REPEAT(연결 대상 = 1순위), 아니면 NEW. 처리 시간: Incident 생성 판정에 문서 구성·검색 시간.
a7: 판정 전 `collect-evidence`로 Event 근거 수집 필수(미수집 run이 있으면 EvidenceNotCollectedError).
지문의 원인 후보 = 실행 전체 근거로 정한 Incident 단위 후보(`incident_root_cause`, 규칙 판 `ROOT_CAUSE_RULE`, 2차 증상 배제).
처리 시간 = 판정 시간 + Event 근거 수집 시간(evidence processing_ms) + 실행 단위 후보 선택 시간 균등 분배.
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
    IncidentTextMatcher,
    JudgmentRepository,
)
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod, fingerprint
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.correlation.domain.incident_document import incident_document
from incident_intelligence.correlation.domain.incident_root_cause import (
    ROOT_CAUSE_RULE,
    CandidateSelection,
    IncidentRootCause,
    incident_root_cause,
)
from incident_intelligence.correlation.domain.judgment import (
    Decision,
    EvidenceRef,
    Judgment,
    JudgmentEvidence,
)
from incident_intelligence.evidence.application.ports import EvidenceRepository
from incident_intelligence.evidence.domain.evidence import EventEvidence, RootCauseCandidate
from incident_intelligence.ingestion.application.ports import EventRepository
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event, ObservationRun

DETECTED_REASON = "first error event of fingerprint"
RUN_ENDED_REASON = "observation run ended"
# a4 REPEAT 최소 점수 (양방향 ts_rank_cd 기하 평균, 정규화 2). 학습 분리 실행 F1 최대 구간 (intelligence/README.md)
DEFAULT_TEXT_MIN_SCORE = 0.085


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
        text_matcher: IncidentTextMatcher | None = None,
        text_min_score: float = DEFAULT_TEXT_MIN_SCORE,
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
        self._text_matcher = text_matcher
        self._text_min_score = text_min_score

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
        if method.uses_text_retrieval and self._text_matcher is None:
            raise ValueError(f"{method}: 전문 검색 전략 미지정")
        for run in pending:
            with self._transaction():
                if method.uses_text_retrieval:
                    self._classify_run_by_text(method, run, report)
                else:
                    self._classify_run(method, run, report)
            report.runs.append(run.run_id)
        return report

    def _classify_run(
        self, method: FingerprintMethod, run: ObservationRun, report: ClassificationReport
    ) -> None:
        open_incidents: dict[str, Incident] = {}
        last_observed: datetime | None = None
        events = self._events.list_events(run.run_id)
        evidences = self._evidence.list_run(run.run_id) if method.uses_evidence and self._evidence else {}
        root: IncidentRootCause | None = None
        shared_ms = 0.0
        if method.uses_evidence:
            selecting = self._timer()
            root = incident_root_cause(
                (event.observed_at, evidences[event.event_id])
                for event in events
                if event.category is not ErrorCategory.POLICY_REJECTION and event.event_id in evidences
            )
            shared_ms = (self._timer() - selecting) * 1000.0 / len(events) if events else 0.0
        for event in events:
            started = self._timer()
            evidence = evidences.get(event.event_id) if method.uses_evidence else None
            judgment = self._judge(method, event, open_incidents, started, evidence, root, shared_ms)
            self._judgments.add(judgment)
            report.decisions[judgment.decision] += 1
            last_observed = event.observed_at
        self._resolve_run(run, open_incidents, last_observed, report)

    def _resolve_run(
        self,
        run: ObservationRun,
        open_incidents: dict[str, Incident],
        last_observed: datetime | None,
        report: ClassificationReport,
    ) -> None:
        candidates = [moment for moment in (run.ended_at, last_observed) if moment is not None]
        resolved_at = max(candidates) if candidates else run.started_at
        for incident in open_incidents.values():
            incident.resolve(resolved_at)
            self._incidents.record_transition(
                incident, IncidentStatus.DETECTED, RUN_ENDED_REASON, resolved_at
            )
        report.incidents += len(open_incidents)

    def _classify_run_by_text(
        self, method: FingerprintMethod, run: ObservationRun, report: ClassificationReport
    ) -> None:
        assert self._text_matcher is not None
        events = self._events.list_events(run.run_id)
        groups: dict[str, list[Event]] = {}
        for event in events:
            started = self._timer()
            if event.category is ErrorCategory.POLICY_REJECTION:
                self._record(
                    report,
                    self._judgment(
                        event, method, fingerprint(event, method), Decision.IGNORED, None, None, started
                    ),
                )
                continue
            groups.setdefault(fingerprint(event, method), []).append(event)
        open_incidents: dict[str, Incident] = {}
        for value, members in groups.items():
            first, *rest = members
            started = self._timer()
            document = incident_document(events, first.observed_at, members[-1].observed_at)
            match = self._text_matcher.find_most_similar(method, document) if document else None
            past = match.incident if match is not None and match.score >= self._text_min_score else None
            repeat_of = past.incident_id if past else None
            incident = Incident.detect(
                self._new_id(), method, value, run.run_id, first.observed_at, repeat_of
            )
            self._incidents.add(incident, DETECTED_REASON)
            self._text_matcher.index(incident, document)
            open_incidents[value] = incident
            decision = Decision.REPEAT if past else Decision.NEW
            self._record(
                report,
                self._judgment(
                    first,
                    method,
                    value,
                    decision,
                    incident.incident_id,
                    repeat_of,
                    started,
                    match.score if match else None,
                ),
            )
            for event in rest:
                self._record(
                    report,
                    self._judgment(
                        event, method, value, Decision.ATTACHED, incident.incident_id, None, self._timer()
                    ),
                )
        last_observed = events[-1].observed_at if events else None
        self._resolve_run(run, open_incidents, last_observed, report)

    def _record(self, report: ClassificationReport, judgment: Judgment) -> None:
        self._judgments.add(judgment)
        report.decisions[judgment.decision] += 1

    def _judgment(
        self,
        event: Event,
        method: FingerprintMethod,
        value: str,
        decision: Decision,
        incident_id: UUID | None,
        repeat_of: UUID | None,
        started: float,
        match_score: float | None = None,
    ) -> Judgment:
        return Judgment(
            judgment_id=self._new_id(),
            event_id=event.event_id,
            method=method,
            fingerprint=value,
            decision=decision,
            incident_id=incident_id,
            repeat_of=repeat_of,
            processing_ms=max(0.0, (self._timer() - started) * 1000.0),
            judged_at=self._clock(),
            match_score=match_score,
        )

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
        root: IncidentRootCause | None = None,
        shared_ms: float = 0.0,
    ) -> Judgment:
        summary: JudgmentEvidence | None = None
        evidence_ms = 0.0
        if method.uses_evidence:
            own = evidence.candidate if evidence is not None else None
            candidate: RootCauseCandidate | None = own
            selection: CandidateSelection | None = None
            if root is not None and event.category is not ErrorCategory.POLICY_REJECTION:
                candidate, selection = root.resolve(evidence)
            summary = JudgmentEvidence(candidate, EvidenceRef.of(evidence), own, selection, ROOT_CAUSE_RULE)
            evidence_ms = (evidence.processing_ms if evidence is not None else 0.0) + shared_ms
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
