"""상시 감시자 1주기 (P7-01): 지표 범위 조회 → 이상 감지 → 감시 Event·감지 감사 기록 → Phase 5 알림 큐 등록.

| 항목 | 규칙 |
| --- | --- |
| 평가 시각 | step 배수 시각 (`floor((now − delay) / step) × step`, delay = 수집 지연 여유). 첫 주기 = `history` 전부터 (기준 학습), 이후 직전 끝 + step부터 |
| 조회 실패 | 예외 전파, 구간 미소비 (다음 주기에 같은 시작부터 재조회) |
| 알림 | 이상 1건 = 알림 1건 (`anomaly_alert`). 감지 기록·큐 등록 한 트랜잭션, 멱등 키 재감지 = DUPLICATE |
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.application.ports import DetectionStore, MetricRangeSource
from incident_intelligence.monitoring.domain.alerting import anomaly_alert
from incident_intelligence.monitoring.domain.detection import Anomaly, Detector, Signal
from incident_intelligence.monitoring.domain.triage import Action, AutomationDecision, Stage

WATCH_ACTOR = "watch"


def align(moment: datetime, step: timedelta) -> datetime:
    seconds = step.total_seconds()
    epoch = moment.timestamp()
    return datetime.fromtimestamp(epoch - (epoch % seconds), UTC)


@dataclass
class WatchStats:
    ticks: int = 0
    samples: int = 0
    failures: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)


class Watch:
    def __init__(
        self,
        metrics: MetricRangeSource,
        store: DetectionStore,
        ingest: QueuedIngest,
        run: ObservationRun,
        step: timedelta,
        history: timedelta,
        detector: Detector | None = None,
        signals: Sequence[Signal] = tuple(Signal),
        series_of: Callable[[Signal], str] = lambda signal: signal.value,
        delay: timedelta = timedelta(0),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        startup_grace: timedelta = timedelta(minutes=2),
    ) -> None:
        if step <= timedelta(0):
            raise ValueError("step은 0초 초과")
        self._metrics = metrics
        self._store = store
        self._ingest = ingest
        self._run = run
        self._step = step
        self._history = history
        self._detector = detector or Detector()
        self._signals = tuple(signals)
        self._series_of = series_of
        self._clock = clock
        self._delay = delay
        self._next: datetime | None = None
        # 기동 시각 − startup_grace 이전 onset: 기준 학습에만 사용, 알림 0건. 재기동 직후 진행 중 장애는 grace 안에서 재감지(멱등 키로 중복 제거)
        # (실측: 기동 4분 전 끝난 직전 시험 장애를 이력에서 감지 → 이미 끝난 장애에 풀 크기 조치 실행, EXP-0014)
        self._armed_from = align(clock() - delay, step) - startup_grace
        self.stats = WatchStats()
        with store.transaction():
            store.save_run(run)

    def tick(self) -> list[Anomaly]:
        end = align(self._clock() - self._delay, self._step)
        start = self._next if self._next is not None else end - self._history
        if start > end:
            return []
        try:
            samples = [
                sample
                for signal in self._signals
                for sample in self._metrics.samples(signal, start, end, self._step)
            ]
        except Exception:
            self.stats.failures += 1
            raise
        self._next = end + self._step
        self.stats.ticks += 1
        self.stats.samples += len(samples)
        anomalies = [a for a in self._detector.observe_all(samples) if a.onset >= self._armed_from]
        for anomaly in anomalies:
            self._emit(anomaly)
        return anomalies

    def _emit(self, anomaly: Anomaly) -> None:
        sent_at = self._clock()
        alert = anomaly_alert(anomaly, self._run.run_id, sent_at)
        decision = AutomationDecision(
            stage=Stage.DETECT,
            subject=alert.alert_key,
            action=Action.ALERT,
            reason=anomaly.signal.value,
            actor=WATCH_ACTOR,
            decided_at=sent_at,
            detail={
                "signal": anomaly.signal.value,
                "family": anomaly.family.value,
                "service": anomaly.service,
                "resource": anomaly.resource,
                "onset": anomaly.onset.isoformat(),
                "detected_at": anomaly.detected_at.isoformat(),
                "value": anomaly.value,
                "baseline": anomaly.baseline,
                "threshold": anomaly.threshold,
                "series": self._series_of(anomaly.signal),
                "event_id": str(alert.event.event_id),
            },
        )
        with self._store.transaction():
            self._store.record_detection(alert, decision)
            outcome = self._ingest.ingest(alert)
        self.stats.outcomes[outcome.value] += 1
