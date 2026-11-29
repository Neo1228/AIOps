"""Worker 분석 시점의 실시간 근거 수집 (P7-02). `AnalyzeGroup`의 근거 저장소 자리에 연결.

`list_events`: 저장된 근거 + 감시 Event 중 미수집 Event의 근거를 이상 구간 trace(`window_evidence`)로 계산·저장 후 반환.
분석 트랜잭션 안 저장 → 분석 롤백 시 근거도 롤백, 재시도 때 재계산. 감시 Event 외 Event는 기존 저장 근거만.
"""

import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from incident_intelligence.evidence.application.collect_evidence import TRACE_FILE_ABSENT
from incident_intelligence.evidence.domain.evidence import EventEvidence, EvidenceKind, TraceLink
from incident_intelligence.monitoring.application.ports import Detection, LiveEvidenceStore, TraceWindowSource
from incident_intelligence.monitoring.domain.alerting import family_of
from incident_intelligence.monitoring.domain.window_evidence import (
    NO_WINDOW_TRACE,
    metric_candidate,
    signal_ref,
    window_finding,
)

DEFAULT_LOOKBACK = timedelta(seconds=30)
PROMETHEUS_LOCATION = "prometheus"


class LiveEvidence:
    def __init__(
        self,
        store: LiveEvidenceStore,
        traces: TraceWindowSource,
        lookback: timedelta = DEFAULT_LOOKBACK,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._store = store
        self._traces = traces
        self._lookback = lookback
        self._clock = clock
        self._timer = timer

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        stored = self._store.list_events(event_ids)
        missing = [event_id for event_id in event_ids if event_id not in stored]
        if not missing:
            return stored
        collected = [self.collect(detection) for detection in self._store.detections(missing).values()]
        if collected:
            self._store.add(collected)
            stored.update({evidence.event_id: evidence for evidence in collected})
        return stored

    def collect(self, detection: Detection) -> EventEvidence:
        started = self._timer()
        event = detection.event
        family = family_of(event)
        if family is None:
            raise ValueError(f"감시 Event 아님: {event.event_id}")
        traces = self._traces.traces_between(event.observed_at - self._lookback, self._clock())
        found = (
            window_finding(family, event.service, traces, detection.threshold) if traces is not None else None
        )
        ref = signal_ref(
            detection.signal,
            event.service,
            f"{PROMETHEUS_LOCATION}@{event.observed_at.isoformat()}",
            detection.series,
            detection.value,
        )
        common = {
            "event_id": event.event_id,
            "run_id": event.run_id,
            "collected_at": self._clock(),
            "metric_signals": (ref,),
        }
        if found is not None:
            return EventEvidence(
                kind=EvidenceKind.TRACE,
                candidate=found.finding.candidate,
                trace_id=found.trace_id,
                trace_link=TraceLink.ANOMALY_WINDOW,
                span_path=found.finding.path,
                processing_ms=self._elapsed(started),
                **common,
            )
        candidate = metric_candidate(detection.signal, event.service, detection.resource)
        if candidate is not None:
            return EventEvidence(
                kind=EvidenceKind.METRIC, candidate=candidate, processing_ms=self._elapsed(started), **common
            )
        return EventEvidence(
            kind=EvidenceKind.NONE,
            candidate=None,
            absence_reason=TRACE_FILE_ABSENT if traces is None else NO_WINDOW_TRACE,
            processing_ms=self._elapsed(started),
            **common,
        )

    def _elapsed(self, started: float) -> float:
        return max(0.0, (self._timer() - started) * 1000.0)
