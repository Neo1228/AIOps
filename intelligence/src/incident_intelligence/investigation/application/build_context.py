"""Context Builder (P4-01): a7 Incident의 기존 분석 결과로 Investigation 입력 구성. 일반 코드, LLM 미사용.

입력 Incident = a7 판정 Incident (Phase 2 a7-v2 원인 후보, Phase 3 b1 변경 순위 재사용).
변경 순위 입력(IncidentContext)은 `rank-changes`와 같은 규칙(change_tracking `incident_contexts`): 시작 시각 = 소속 첫 Event,
원인 후보 = Incident 생성 판정 후보, trace 경로 서비스·지표 근거 단어 = 소속 Event 근거. 다른 기능 유스케이스 모듈
import 금지(design-conventions §9) → 도메인 함수(`signal_terms`)로 같은 규칙 구성.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from incident_intelligence.change_tracking.application.ports import ChangeRepository
from incident_intelligence.change_tracking.domain.ranking import (
    ChangeRankingMethod,
    IncidentContext,
    candidate_window,
    rank_changes,
    signal_terms,
)
from incident_intelligence.correlation.application.ports import JudgedEvent, JudgmentRepository
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.evidence.application.ports import EvidenceRepository
from incident_intelligence.evidence.domain.evidence import EventEvidence, MetricSignalRef
from incident_intelligence.investigation.domain.context import InvestigationContext

INCIDENT_METHOD = FingerprintMethod.A7
DEFAULT_WINDOW_SECONDS = 300.0  # 후보 변경 구간 (Phase 3 rank-changes 기본값과 같은 값)
MAX_CONTEXT_TRACES = 3
MAX_CONTEXT_SIGNALS = 5
MAX_CONTEXT_CHANGES = 3


class IncidentNotFoundError(ValueError):
    pass


@dataclass(frozen=True)
class IncidentRef:
    incident_id: UUID
    run_id: str
    started_at: datetime


class BuildContext:
    def __init__(
        self,
        judgments: JudgmentRepository,
        evidence: EvidenceRepository,
        changes: ChangeRepository | None = None,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
    ) -> None:
        self._judgments = judgments
        self._evidence = evidence
        self._changes = changes
        self._window = timedelta(seconds=window_seconds)
        self._members: dict[UUID, list[JudgedEvent]] | None = None
        self._run_evidence: dict[str, dict[UUID, EventEvidence]] = {}

    def _incidents(self) -> dict[UUID, list[JudgedEvent]]:
        if self._members is None:
            members: dict[UUID, list[JudgedEvent]] = defaultdict(list)
            for event in self._judgments.list_judged_events(INCIDENT_METHOD):
                if event.incident_id is not None:
                    members[event.incident_id].append(event)
            self._members = dict(members)
        return self._members

    def _evidence_of(self, run_id: str) -> dict[UUID, EventEvidence]:
        if run_id not in self._run_evidence:
            self._run_evidence[run_id] = self._evidence.list_run(run_id)
        return self._run_evidence[run_id]

    def incidents(self, run_id: str | None = None) -> list[IncidentRef]:
        """a7 Incident 목록 (시작 시각 순). run_id 지정 시 해당 실행만."""
        refs = [
            IncidentRef(incident_id, events[0].run_id, min(event.observed_at for event in events))
            for incident_id, events in self._incidents().items()
            if run_id is None or events[0].run_id == run_id
        ]
        return sorted(refs, key=lambda ref: (ref.started_at, str(ref.incident_id)))

    def find(self, incident_id: UUID) -> IncidentRef:
        events = self._incidents().get(incident_id)
        if not events:
            raise IncidentNotFoundError(f"a7 Incident 없음: {incident_id} (선행: classify --method a7)")
        return IncidentRef(incident_id, events[0].run_id, min(event.observed_at for event in events))

    def build(self, incident_id: UUID) -> InvestigationContext:
        events = self._incidents().get(incident_id)
        if not events:
            raise IncidentNotFoundError(f"a7 Incident 없음: {incident_id} (선행: classify --method a7)")
        creating_events = [event for event in events if event.decision.is_reviewable]
        creating = creating_events[0] if creating_events else events[0]
        selection = creating.evidence.selection if creating.evidence else None
        candidates = [
            e.evidence.candidate for e in creating_events + events if e.evidence and e.evidence.candidate
        ]
        run_evidence = self._evidence_of(events[0].run_id)
        found = [e for event in events if (e := run_evidence.get(event.event_id)) is not None]
        ranking = IncidentContext(
            incident_id=incident_id,
            run_id=events[0].run_id,
            started_at=min(event.observed_at for event in events),
            root_cause=candidates[0] if candidates else None,
            path_services=frozenset(step.service for evidence in found for step in evidence.span_path),
            signal_terms=signal_terms(signal for evidence in found for signal in evidence.metric_signals),
        )
        cause = ranking.root_cause
        # 원인 후보 서비스를 가리키는 Event 근거의 trace 우선 (근거 등급 높은 trace부터 조사)
        ordered = sorted(
            (e for e in found if e.trace_id),
            key=lambda e: (
                0 if cause and e.candidate and e.candidate.service == cause.service else 1,
                e.collected_at,
                str(e.event_id),
            ),
        )
        trace_ids = tuple(dict.fromkeys(e.trace_id for e in ordered if e.trace_id))[:MAX_CONTEXT_TRACES]
        signals: dict[tuple[str, str, str], MetricSignalRef] = {}
        for evidence in found:
            for signal in evidence.metric_signals:
                signals.setdefault((signal.kind, signal.service, signal.series), signal)
        changes = ()
        if self._changes is not None:
            candidates = self._changes.list_between(*candidate_window(ranking, self._window))
            changes = tuple(rank_changes(ranking, candidates, ChangeRankingMethod.B1, self._window))
        return InvestigationContext(
            incident_id=incident_id,
            run_id=ranking.run_id,
            started_at=ranking.started_at,
            ended_at=max(event.observed_at for event in events),
            fingerprint=creating.fingerprint,
            event_counts=Counter(event.service for event in events),
            root_cause_candidate=cause,
            selection=selection.value if selection is not None else None,
            trace_ids=trace_ids,
            path_services=tuple(sorted(ranking.path_services)),
            metric_signals=tuple(signals.values())[:MAX_CONTEXT_SIGNALS],
            change_candidates=changes[:MAX_CONTEXT_CHANGES],
            ranking=ranking,
        )
