"""조치 확인용 현재 신호 값 (감시자와 같은 PromQL, `monitoring.adapters.prometheus_http`).

평가 시각 = 지금 − delay (scrape 반영 여유). 집계 구간 = range_seconds (감지 60초보다 짧은 구간 → 해제 후 정상화 판단 지연 축소).
"""

import math
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from incident_intelligence.monitoring.adapters.prometheus_http import PrometheusRangeSource
from incident_intelligence.monitoring.domain.detection import Signal

DEFAULT_RANGE_SECONDS = 30
DEFAULT_DELAY = timedelta(seconds=5)
STEP = timedelta(seconds=15)


class PrometheusSignalProbe:
    def __init__(
        self,
        base_url: str,
        range_seconds: int = DEFAULT_RANGE_SECONDS,
        delay: timedelta = DEFAULT_DELAY,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._source = PrometheusRangeSource(base_url, range_seconds)
        self._delay = delay
        self._clock = clock

    def current(self, signal: str) -> Mapping[str, float]:
        at = self._clock() - self._delay
        samples = self._source.samples(Signal(signal), at, at, STEP)
        return {sample.service: sample.value for sample in samples if not math.isinf(sample.value)}
