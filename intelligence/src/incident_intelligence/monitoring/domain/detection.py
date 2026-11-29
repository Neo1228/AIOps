"""상시 감시 이상 감지 규칙 (P7-01). 규칙·통계 기반, LLM 미사용 (AGENTS.md R5). 서비스·장애 이름 없는 일반 규칙 (R4).

신호 = 서비스(Prometheus job)별 시계열 1개. 표본 = 평가 시각 t의 값 (구간 `[t − range, t]` 집계).

| 신호 | 계열 | 값 | 이상 조건 (b = 기준) |
| --- | --- | --- | --- |
| ERROR_RATIO | ERRORS | 5xx 요청 / 전체 요청 (`/actuator` 제외) | v ≥ max(b + 0.2, 0.1) |
| LATENCY_P95 | LATENCY | 서버 요청 p95 (`histogram_quantile`) | v ≥ max(2b, b + 0.5 s) (`metric.py` 지연 규칙과 같은 상수) |
| POOL_PENDING | SATURATION | 커넥션 풀 대기 수 최대값 | v ≥ max(b + 1, 1) |
| POOL_TIMEOUT | SATURATION | 커넥션 획득 timeout 증가량 | v ≥ max(b + 1, 1) |
| TIMEOUT | TIMEOUT | 408·504 응답 + `error_type` timeout 요청 증가량 | v ≥ max(b + 1, 1) |

| 단계 | 규칙 |
| --- | --- |
| 기준 | 이상 아닌 최근 표본 `baseline_windows`개의 중앙값. `min_baseline`개 미만 = 판정 보류(warmup, 표본은 기준에 적재) |
| 지속 | 연속 `min_windows`개 이상 표본 → 알림 1건 (onset = 첫 이상 표본 시각). 단발 급증 오탐 억제 |
| 해제 | 발화 후 연속 `clear_windows`개 정상 표본 → 재무장 (같은 이상 지속 중 재알림 0) |
| 결측 | NaN·무트래픽 표본 = 연속 끊김, 기준 미적재 |

임계 상수 = 가정값 (EXP-0013에서 오탐·미탐 측정).
"""

import math
import statistics
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from incident_intelligence.evidence.domain.metric import LATENCY_FLOOR_SECONDS, LATENCY_RATIO

DEFAULT_MIN_WINDOWS = 2
DEFAULT_CLEAR_WINDOWS = 2
DEFAULT_BASELINE_WINDOWS = 20
DEFAULT_MIN_BASELINE = 4


class SignalFamily(StrEnum):
    """그룹 단위 (알림 그룹 키 = 계열 + 서비스 + 시간 창)."""

    ERRORS = "ERRORS"
    LATENCY = "LATENCY"
    SATURATION = "SATURATION"
    TIMEOUT = "TIMEOUT"


class Signal(StrEnum):
    ERROR_RATIO = "ERROR_RATIO"
    LATENCY_P95 = "LATENCY_P95"
    POOL_PENDING = "POOL_PENDING"
    POOL_TIMEOUT = "POOL_TIMEOUT"
    TIMEOUT = "TIMEOUT"

    @property
    def family(self) -> SignalFamily:
        return FAMILIES[self]


FAMILIES = {
    Signal.ERROR_RATIO: SignalFamily.ERRORS,
    Signal.LATENCY_P95: SignalFamily.LATENCY,
    Signal.POOL_PENDING: SignalFamily.SATURATION,
    Signal.POOL_TIMEOUT: SignalFamily.SATURATION,
    Signal.TIMEOUT: SignalFamily.TIMEOUT,
}


@dataclass(frozen=True)
class Threshold:
    """이상 하한 = max(b × ratio, b + delta, minimum)."""

    ratio: float = 0.0
    delta: float = 0.0
    minimum: float = 0.0

    def limit(self, baseline: float) -> float:
        return max(baseline * self.ratio, baseline + self.delta, self.minimum)


THRESHOLDS = {
    Signal.ERROR_RATIO: Threshold(delta=0.2, minimum=0.1),
    Signal.LATENCY_P95: Threshold(ratio=LATENCY_RATIO, delta=LATENCY_FLOOR_SECONDS),
    Signal.POOL_PENDING: Threshold(delta=1.0, minimum=1.0),
    Signal.POOL_TIMEOUT: Threshold(delta=1.0, minimum=1.0),
    Signal.TIMEOUT: Threshold(delta=1.0, minimum=1.0),
}


@dataclass(frozen=True)
class Sample:
    """서비스 1개 신호의 평가 시각 표본. resource = 자원 라벨(커넥션 풀 이름 등), 없으면 None."""

    signal: Signal
    service: str
    at: datetime
    value: float
    resource: str | None = None


@dataclass(frozen=True)
class Anomaly:
    signal: Signal
    service: str
    onset: datetime  # 첫 이상 표본 시각
    detected_at: datetime  # min_windows 번째 이상 표본 시각
    value: float  # 연속 이상 표본 최대값
    baseline: float
    threshold: float
    resource: str | None = None

    @property
    def family(self) -> SignalFamily:
        return self.signal.family

    @property
    def alert_key(self) -> str:
        """멱등 키 = 신호 + 서비스 + onset 시각. 감시자 재시작 후 같은 이상 재감지 = 같은 키 (중복 수신 무시)."""
        return f"{self.signal.value}:{self.service}@{self.onset.isoformat()}"


@dataclass(frozen=True)
class DetectionSettings:
    min_windows: int = DEFAULT_MIN_WINDOWS
    clear_windows: int = DEFAULT_CLEAR_WINDOWS
    baseline_windows: int = DEFAULT_BASELINE_WINDOWS
    min_baseline: int = DEFAULT_MIN_BASELINE

    def __post_init__(self) -> None:
        if min(self.min_windows, self.clear_windows, self.min_baseline) < 1:
            raise ValueError("min_windows·clear_windows·min_baseline은 1 이상")
        if self.baseline_windows < self.min_baseline:
            raise ValueError("baseline_windows는 min_baseline 이상")


@dataclass
class _SeriesState:
    baseline: deque[float]
    streak: list[Sample] = field(default_factory=list)
    firing: bool = False
    normal_run: int = 0
    last_at: datetime | None = None


class Detector:
    """서비스·신호별 상태 (프로세스 메모리). 같은 시각 이하 표본 재입력 무시 (주기 조회 구간 겹침 대비)."""

    def __init__(self, settings: DetectionSettings | None = None) -> None:
        self._settings = settings or DetectionSettings()
        self._series: dict[tuple[Signal, str], _SeriesState] = {}

    def observe_all(self, samples: Iterable[Sample]) -> list[Anomaly]:
        anomalies = [
            anomaly
            for sample in sorted(samples, key=lambda s: (s.at, s.signal.value, s.service))
            if (anomaly := self.observe(sample)) is not None
        ]
        return anomalies

    def observe(self, sample: Sample) -> Anomaly | None:
        settings = self._settings
        state = self._series.setdefault(
            (sample.signal, sample.service), _SeriesState(deque(maxlen=settings.baseline_windows))
        )
        if state.last_at is not None and sample.at <= state.last_at:
            return None
        state.last_at = sample.at
        if math.isnan(sample.value) or math.isinf(sample.value):
            state.streak.clear()
            return None
        if len(state.baseline) < settings.min_baseline:
            state.baseline.append(sample.value)
            return None
        baseline = statistics.median(state.baseline)
        limit = THRESHOLDS[sample.signal].limit(baseline)
        if sample.value < limit:
            state.streak.clear()
            state.baseline.append(sample.value)
            if state.firing:
                state.normal_run += 1
                if state.normal_run >= settings.clear_windows:
                    state.firing = False
            return None
        state.normal_run = 0
        if state.firing:
            return None
        state.streak.append(sample)
        if len(state.streak) < settings.min_windows:
            return None
        state.firing = True
        first = state.streak[0]
        peak = max(state.streak, key=lambda s: s.value)
        return Anomaly(
            signal=sample.signal,
            service=sample.service,
            onset=first.at,
            detected_at=sample.at,
            value=peak.value,
            baseline=baseline,
            threshold=limit,
            resource=peak.resource,
        )
