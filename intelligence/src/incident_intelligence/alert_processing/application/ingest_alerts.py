"""알림 수신 (P5-02 E1 동기 분석, P5-03 E2 큐 등록·Backpressure).

| 방식 | 수신 처리 | 응답 |
| --- | --- | --- |
| E1 `SyncIngest` | 알림 저장 + 그룹 분석(요청 알림 판정) | 분석 완료 후 ACCEPTED (중복 키도 다시 분석: 기준선) |
| E2 `QueuedIngest` | 적체 상한 확인 → 알림 저장 + 그룹 작업 등록 | ACCEPTED, DUPLICATE, REJECTED(적체 상한, HTTP 429 대응) |

E2 적체 조회는 `backlog_ttl` 동안 재사용 (수신마다 집계 조회 방지). 상한 판정 오차 = 그 사이 유입량.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ports import AlertQueue, AlertStore
from incident_intelligence.alert_processing.domain.alert import (
    DEFAULT_GROUP_WINDOW,
    Alert,
    IngestOutcome,
    group_key,
)

DEFAULT_GROUP_WAIT = timedelta(milliseconds=500)
DEFAULT_BACKLOG_TTL_SECONDS = 0.1


class BacklogGauge:
    """프로세스 공용 적체 값 캐시 (수신 스레드 간 공유)."""

    def __init__(
        self, ttl_seconds: float = DEFAULT_BACKLOG_TTL_SECONDS, timer: Callable[[], float] = time.monotonic
    ):
        self._ttl = ttl_seconds
        self._timer = timer
        self._lock = threading.Lock()
        self._value = 0
        self._read_at: float | None = None

    def read(self, query: Callable[[], int]) -> int:
        with self._lock:
            now = self._timer()
            if self._read_at is None or now - self._read_at >= self._ttl:
                self._value = query()
                self._read_at = now
            return self._value


class QueuedIngest:
    def __init__(
        self,
        queue: AlertQueue,
        backlog_limit: int | None,
        gauge: BacklogGauge | None = None,
        window: timedelta = DEFAULT_GROUP_WINDOW,
        group_wait: timedelta = DEFAULT_GROUP_WAIT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._queue = queue
        self._limit = backlog_limit
        self._gauge = gauge or BacklogGauge()
        self._window = window
        self._group_wait = group_wait
        self._clock = clock

    def ingest(self, alert: Alert) -> IngestOutcome:
        if self._limit is not None and self._gauge.read(self._queue.backlog) >= self._limit:
            return IngestOutcome.REJECTED
        now = self._clock()
        return self._queue.enqueue(alert, group_key(alert, self._window), now, now + self._group_wait)


class SyncIngest:
    def __init__(
        self,
        store: AlertStore,
        analyze: AnalyzeGroup,
        window: timedelta = DEFAULT_GROUP_WINDOW,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        worker: str | None = None,
    ) -> None:
        self._store = store
        self._analyze = analyze
        self._window = window
        self._clock = clock
        self._worker = worker

    def ingest(self, alert: Alert) -> IngestOutcome:
        key = group_key(alert, self._window)
        self._store.add_alert(alert, key, self._clock())
        self._analyze.sync(key, alert.alert_key, self._worker)
        return IngestOutcome.ACCEPTED
