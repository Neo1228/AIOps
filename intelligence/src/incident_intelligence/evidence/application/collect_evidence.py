"""실행 1개의 오류 Event별 원인 후보·근거 수집 (P2-01·P2-02).

| 순서 | 규칙 |
| --- | --- |
| trace 연결 | Event의 trace_id. 없고 HTTP 상태가 있는 엣지 응답 기록이면 시작 시각·상태 코드로 진입 SERVER span 연결 |
| trace 근거 | 연결한 trace의 원인 후보(`trace.find_root_cause`) → TRACE |
| 지표 근거 | trace 근거 없음: Event 시각 구간 신호 중 최우선 신호(`metric.candidate_of`) → METRIC |
| 근거 없음 | NONE + 사유(`trace_file_absent`, `event_without_trace_id`, `edge_span_unmatched`, `edge_span_ambiguous`, `trace_not_found`, `no_metric_signal`) |

TRACE 근거에도 같은 구간 지표 신호를 함께 기록. processing_ms = Event 1건 근거 계산 시간 + 실행 원본 읽기 시간 균등 분배.
"""

import time
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from incident_intelligence.evidence.application.ports import (
    EvidenceRepository,
    MetricSnapshotSource,
    TraceSource,
)
from incident_intelligence.evidence.domain.evidence import EventEvidence, EvidenceKind, TraceLink
from incident_intelligence.evidence.domain.metric import MetricTimeline, candidate_of
from incident_intelligence.evidence.domain.trace import TraceFinding, TraceIndex, find_root_cause
from incident_intelligence.ingestion.application.ports import EventRepository
from incident_intelligence.ingestion.domain.event import Event

TRACE_FILE_ABSENT = "trace_file_absent"
EVENT_WITHOUT_TRACE_ID = "event_without_trace_id"
TRACE_NOT_FOUND = "trace_not_found"
NO_METRIC_SIGNAL = "no_metric_signal"


@dataclass
class EvidenceReport:
    run_id: str
    events: int = 0
    traces: int | None = None  # trace 파일 부재면 None
    kinds: Counter[EvidenceKind] = field(default_factory=Counter)
    time_matched: int = 0
    absence_reasons: Counter[str] = field(default_factory=Counter)


class CollectEvidence:
    def __init__(
        self,
        events: EventRepository,
        traces: TraceSource,
        metrics: MetricSnapshotSource,
        evidence: EvidenceRepository,
        transaction: Callable[[], AbstractContextManager[object]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._events = events
        self._traces = traces
        self._metrics = metrics
        self._evidence = evidence
        self._transaction = transaction
        self._clock = clock
        self._timer = timer

    def execute(self, run_id: str) -> EvidenceReport:
        events = self._events.list_events(run_id)
        report = EvidenceReport(run_id, events=len(events))
        loading = self._timer()
        index = self._traces.read_traces(run_id)
        timeline = MetricTimeline.of(self._metrics.read_snapshots(run_id))
        shared_ms = (self._timer() - loading) * 1000.0 / len(events) if events else 0.0
        report.traces = index.trace_count if index is not None else None
        findings: dict[str, TraceFinding | None] = {}
        collected: list[EventEvidence] = []
        for event in events:
            started = self._timer()
            evidence = self._collect(event, index, timeline, findings, started, shared_ms)
            collected.append(evidence)
            report.kinds[evidence.kind] += 1
            report.time_matched += (
                evidence.trace_link is TraceLink.EDGE_SPAN_TIME_MATCH and evidence.kind is EvidenceKind.TRACE
            )
            if evidence.absence_reason:
                report.absence_reasons[evidence.absence_reason] += 1
        with self._transaction():
            self._evidence.replace_run(run_id, collected)
        return report

    def _collect(
        self,
        event: Event,
        index: TraceIndex | None,
        timeline: MetricTimeline,
        findings: dict[str, TraceFinding | None],
        started: float,
        shared_ms: float,
    ) -> EventEvidence:
        trace_id, link, reason = self._link(event, index)
        finding: TraceFinding | None = None
        if trace_id is not None and index is not None:
            if trace_id not in findings:
                findings[trace_id] = find_root_cause(index.spans_of(trace_id))
            finding = findings[trace_id]
            if finding is None:
                reason = TRACE_NOT_FOUND
        signals = timeline.signals_near(event.observed_at)
        refs = tuple(dict.fromkeys(signal.ref() for signal in signals))
        common = {
            "event_id": event.event_id,
            "run_id": event.run_id,
            "collected_at": self._clock(),
            "trace_id": trace_id,
            "trace_link": link,
            "metric_signals": refs,
        }
        if finding is not None:
            kind, candidate, path, reason = EvidenceKind.TRACE, finding.candidate, finding.path, None
        else:
            candidate = candidate_of(signals)
            kind = EvidenceKind.METRIC if candidate is not None else EvidenceKind.NONE
            path = ()
            if candidate is None:
                reason = f"{reason}; {NO_METRIC_SIGNAL}" if reason else NO_METRIC_SIGNAL
        return EventEvidence(
            kind=kind,
            candidate=candidate,
            span_path=path,
            absence_reason=reason,
            processing_ms=(self._timer() - started) * 1000.0 + shared_ms,
            **common,
        )

    @staticmethod
    def _link(event: Event, index: TraceIndex | None) -> tuple[str | None, TraceLink | None, str | None]:
        trace_id = event.trace_id if event.trace_id and event.trace_id.strip("0") else None
        if trace_id is not None:
            return trace_id, TraceLink.EVENT_TRACE_ID, TRACE_FILE_ABSENT if index is None else None
        if event.http_status is None:
            return None, None, EVENT_WITHOUT_TRACE_ID
        if index is None:
            return None, None, TRACE_FILE_ABSENT
        match = index.match_edge(event.observed_at, event.http_status)
        return match.trace_id, TraceLink.EDGE_SPAN_TIME_MATCH, match.reason
