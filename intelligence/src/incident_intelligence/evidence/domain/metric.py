"""지표 스냅샷 구간의 서비스별 이상 신호 (P2-02). 서비스·시나리오 이름 없는 일반 규칙 (AGENTS.md R4·R5).

구간 = 같은 서비스의 연속 스냅샷 2개(before → after). counter 변화량 = after − before (음수면 재시작으로 보고 after).

| 신호 (우선순위 순) | 조건 | 원인 후보 |
| --- | --- | --- |
| POOL_SATURATION | `hikaricp_connections_timeout_total` 변화량 > 0, 또는 `hikaricp_connections_pending`(after) > 0 | (서비스, `db.client.connection pool=<pool>`, `timeout`·`saturation`) |
| CLIENT_TIMEOUT | `_count`·`_total` 시계열 중 `error_type` 라벨에 timeout 포함, 변화량 > 0 | (서비스, 연산 라벨, `timeout`) |
| SERVER_ERROR | `http_server_request_duration_seconds_count`의 상태 ≥ 500(`/actuator` 제외), 변화량 > 0 | (서비스, `<method> <route>`, `timeout`(408·504)·`http_<code>`) |
| LATENCY_SHIFT | 같은 히스토그램 구간 p95 ≥ max(기준 p95 × `LATENCY_RATIO`, 기준 p95 + `LATENCY_FLOOR_SECONDS`), 구간·기준 요청 각 `LATENCY_MIN_REQUESTS` 이상 | (서비스, `<method> <route>`, `latency`) |

기준(baseline) = 실행의 첫 구간. 우선순위 근거: USE 방법(포화 → 오류)과 같은 순서로 자원 포화를 오류 응답보다 원인 쪽으로 판단.
Event 연결: Event 시각이 속한 구간과 다음 구간 (요청 완료 시 기록되는 counter의 timeout 지연 반영).
"""

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from incident_intelligence.evidence.domain.evidence import MetricSignalRef, RootCauseCandidate

LATENCY_RATIO = 2.0
LATENCY_FLOOR_SECONDS = 0.5
LATENCY_MIN_REQUESTS = 3
LATENCY_QUANTILE = 0.95
SERVER_HISTOGRAM = "http_server_request_duration_seconds"
POOL_TIMEOUTS = "hikaricp_connections_timeout_total"
POOL_PENDING = "hikaricp_connections_pending"
EXCLUDED_ROUTE_PREFIX = "/actuator"
TIMEOUT_PATTERN = re.compile(r"time[d_ ]?out", re.IGNORECASE)
OPERATION_LABELS = ("gen_ai_operation_name", "http_route", "uri", "operation", "method")
STATUS_LABELS = ("http_response_status_code", "status")
ROUTE_LABELS = ("http_route", "uri")
METHOD_LABELS = ("http_request_method", "method")
TIMEOUT_STATUSES = frozenset({"408", "504"})

Labels = tuple[tuple[str, str], ...]
SeriesKey = tuple[str, Labels]


class SignalKind(StrEnum):
    POOL_SATURATION = "POOL_SATURATION"
    CLIENT_TIMEOUT = "CLIENT_TIMEOUT"
    SERVER_ERROR = "SERVER_ERROR"
    LATENCY_SHIFT = "LATENCY_SHIFT"


SIGNAL_RANK = {kind: rank for rank, kind in enumerate(SignalKind)}


@dataclass(frozen=True)
class MetricSnapshot:
    """서비스 1개의 Prometheus 노출 형식 스냅샷. location = 실행 디렉터리 기준 파일 경로."""

    service: str
    boundary: int
    taken_at: datetime
    location: str
    samples: Mapping[SeriesKey, float]


@dataclass(frozen=True)
class MetricSignal:
    kind: SignalKind
    service: str
    operation: str
    error_type: str
    value: float
    series: str
    location: str  # 구간 끝 스냅샷
    start: datetime
    end: datetime

    def ref(self) -> MetricSignalRef:
        return MetricSignalRef(
            self.kind.value, self.service, self.location, self.series, round(self.value, 6)
        )


def series_text(key: SeriesKey) -> str:
    name, labels = key
    return name + ("{" + ",".join(f'{k}="{v}"' for k, v in labels) + "}" if labels else "")


def _delta(before: Mapping[SeriesKey, float], after: Mapping[SeriesKey, float], key: SeriesKey) -> float:
    current = after.get(key, 0.0)
    previous = before.get(key, 0.0)
    return current - previous if current >= previous else current


def _label(labels: Labels, names: Sequence[str]) -> str | None:
    values = dict(labels)
    return next((values[name] for name in names if values.get(name)), None)


def detect_signals(
    before: MetricSnapshot,
    after: MetricSnapshot,
    baseline: tuple[MetricSnapshot, MetricSnapshot] | None = None,
) -> list[MetricSignal]:
    """구간 1개(before → after)의 신호. baseline = 같은 서비스의 첫 구간(지연 비교 기준)."""
    signals: list[MetricSignal] = []

    def emit(kind: SignalKind, operation: str, error_type: str, value: float, key: SeriesKey) -> None:
        signals.append(
            MetricSignal(
                kind,
                after.service,
                operation,
                error_type,
                value,
                series_text(key),
                after.location,
                before.taken_at,
                after.taken_at,
            )
        )

    pools_with_timeouts: set[str] = set()
    for key in after.samples:
        name, labels = key
        if name == POOL_TIMEOUTS and (delta := _delta(before.samples, after.samples, key)) > 0:
            pool = _label(labels, ("pool",)) or "-"
            pools_with_timeouts.add(pool)
            emit(SignalKind.POOL_SATURATION, f"db.client.connection pool={pool}", "timeout", delta, key)
    for key, value in after.samples.items():
        name, labels = key
        pool = _label(labels, ("pool",)) or "-"
        if name == POOL_PENDING and value > 0 and pool not in pools_with_timeouts:
            emit(SignalKind.POOL_SATURATION, f"db.client.connection pool={pool}", "saturation", value, key)
    for key in after.samples:
        name, labels = key
        if not (name.endswith("_count") or name.endswith("_total")) or name == POOL_TIMEOUTS:
            continue
        error_type = _label(labels, ("error_type",))
        if error_type and TIMEOUT_PATTERN.search(error_type):
            delta = _delta(before.samples, after.samples, key)
            if delta > 0:
                operation = _label(labels, OPERATION_LABELS) or name.rsplit("_", 1)[0]
                emit(SignalKind.CLIENT_TIMEOUT, operation, "timeout", delta, key)
    for key in after.samples:
        name, labels = key
        if name != f"{SERVER_HISTOGRAM}_count":
            continue
        status = _label(labels, STATUS_LABELS)
        route = _label(labels, ROUTE_LABELS) or "-"
        if (
            status is None
            or not status.isdigit()
            or int(status) < 500
            or route.startswith(EXCLUDED_ROUTE_PREFIX)
        ):
            continue
        delta = _delta(before.samples, after.samples, key)
        if delta > 0:
            operation = " ".join(filter(None, (_label(labels, METHOD_LABELS), route)))
            error_type = "timeout" if status in TIMEOUT_STATUSES else f"http_{status}"
            emit(SignalKind.SERVER_ERROR, operation, error_type, delta, key)
    if baseline is not None:
        reference = _route_buckets(baseline[0], baseline[1])
        for route_key, buckets in _route_buckets(before, after).items():
            base = reference.get(route_key)
            if base is None:
                continue
            p95, count = _quantile(buckets)
            base_p95, base_count = _quantile(base)
            if (
                count < LATENCY_MIN_REQUESTS
                or base_count < LATENCY_MIN_REQUESTS
                or p95 is None
                or base_p95 is None
            ):
                continue
            if p95 >= max(base_p95 * LATENCY_RATIO, base_p95 + LATENCY_FLOOR_SECONDS):
                method, route = route_key
                key = (f"{SERVER_HISTOGRAM}_bucket", (("http_request_method", method), ("http_route", route)))
                emit(SignalKind.LATENCY_SHIFT, f"{method} {route}".strip(), "latency", p95, key)
    return signals


def _route_buckets(
    before: MetricSnapshot, after: MetricSnapshot
) -> dict[tuple[str, str], dict[float, float]]:
    """(method, route)별 누적 bucket 변화량 (상태 코드 합산)."""
    grouped: dict[tuple[str, str], dict[float, float]] = defaultdict(lambda: defaultdict(float))
    for key in after.samples:
        name, labels = key
        if name != f"{SERVER_HISTOGRAM}_bucket":
            continue
        route = _label(labels, ROUTE_LABELS) or "-"
        bound = _label(labels, ("le",))
        if route.startswith(EXCLUDED_ROUTE_PREFIX) or bound is None:
            continue
        upper = math.inf if bound in ("+Inf", "Inf") else float(bound)
        grouped[(_label(labels, METHOD_LABELS) or "", route)][upper] += _delta(
            before.samples, after.samples, key
        )
    return grouped


def _quantile(buckets: Mapping[float, float]) -> tuple[float | None, float]:
    """누적 bucket → 분위 상한(bucket 경계)과 요청 수."""
    if not buckets:
        return None, 0.0
    ordered = sorted(buckets.items())
    total = ordered[-1][1]
    if total <= 0:
        return None, 0.0
    target = LATENCY_QUANTILE * total
    for upper, cumulative in ordered:
        if cumulative >= target:
            return (upper if math.isfinite(upper) else ordered[-2][0] if len(ordered) > 1 else None), total
    return None, total


Interval = tuple[datetime, datetime, tuple[MetricSignal, ...]]


@dataclass(frozen=True)
class MetricTimeline:
    """실행 1개의 서비스별 구간 신호. 구간 = 같은 서비스의 연속 스냅샷 경계."""

    intervals: Mapping[str, tuple[Interval, ...]]

    @classmethod
    def of(cls, snapshots: Iterable[MetricSnapshot]) -> "MetricTimeline":
        by_service: dict[str, list[MetricSnapshot]] = defaultdict(list)
        for snapshot in snapshots:
            by_service[snapshot.service].append(snapshot)
        intervals: dict[str, tuple[Interval, ...]] = {}
        for service, series in sorted(by_service.items()):
            series.sort(key=lambda snapshot: (snapshot.boundary, snapshot.taken_at))
            pairs = list(zip(series, series[1:], strict=False))
            baseline = pairs[0] if pairs else None
            intervals[service] = tuple(
                (before.taken_at, after.taken_at, tuple(detect_signals(before, after, baseline)))
                for before, after in pairs
            )
        return cls(intervals)

    def signals_near(self, moment: datetime) -> list[MetricSignal]:
        """서비스마다 moment가 속한 구간(없으면 가장 가까운 구간)과 다음 구간의 신호."""
        selected: list[MetricSignal] = []
        for series in self.intervals.values():
            if not series:
                continue
            index = next((i for i, (start, end, _) in enumerate(series) if start <= moment < end), None)
            if index is None:
                index = 0 if moment < series[0][0] else len(series) - 1
            for _, _, signals in series[index : index + 2]:
                selected.extend(signals)
        return selected


def candidate_of(signals: Sequence[MetricSignal]) -> RootCauseCandidate | None:
    """우선순위 최상위 신호 → 원인 후보 (동률: 큰 값, 서비스·연산 이름 순)."""
    if not signals:
        return None
    best = min(
        signals,
        key=lambda signal: (SIGNAL_RANK[signal.kind], -signal.value, signal.service, signal.operation),
    )
    return RootCauseCandidate(best.service, best.operation, best.error_type)
