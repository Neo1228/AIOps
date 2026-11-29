"""Prometheus HTTP API 범위 조회 (`/api/v1/query_range`, <https://prometheus.io/docs/prometheus/latest/querying/api/>).

서비스 = `job` 라벨. 결측(`NaN`, 0/0)은 NaN 표본. 증가량 신호는 `up` 기준 0 보충 (오류 시계열 미생성 서비스 = 0).
자원 라벨(`pool`)이 여러 개인 서비스는 같은 시각 최대값 1개 (자원 라벨 = 최대값 시계열).
"""

import json
import math
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from incident_intelligence.monitoring.domain.detection import Sample, Signal

DEFAULT_TIMEOUT_SECONDS = 10.0
SERVER = "http_server_request_duration_seconds"
NOT_ACTUATOR = 'http_route!~"/actuator.*"'
TIMEOUT_ERROR = 'error_type=~"(?i).*time[d_ ]?out.*"'
ZERO_FILL = "sum by (job) (up) * 0"


def signal_queries(range_seconds: int) -> dict[Signal, tuple[str, ...]]:
    """신호별 PromQL (여러 개면 서비스·시각별 합)."""
    window = f"[{range_seconds}s]"
    requests = f"sum by (job) (increase({SERVER}_count{{{NOT_ACTUATOR}}}{window}))"
    errors = (
        f'sum by (job) (increase({SERVER}_count{{{NOT_ACTUATOR},http_response_status_code=~"5.."}}{window}))'
    )
    return {
        Signal.ERROR_RATIO: (f"({errors} or {requests} * 0) / {requests}",),
        Signal.LATENCY_P95: (
            f"histogram_quantile(0.95, sum by (job, le) (rate({SERVER}_bucket{{{NOT_ACTUATOR}}}{window})))",
        ),
        Signal.POOL_PENDING: (f"max by (job, pool) (max_over_time(hikaricp_connections_pending{window}))",),
        Signal.POOL_TIMEOUT: (f"sum by (job, pool) (increase(hikaricp_connections_timeout_total{window}))",),
        Signal.TIMEOUT: (
            f'sum by (job) (increase({SERVER}_count{{{NOT_ACTUATOR},http_response_status_code=~"408|504"}}{window}))'
            f" or {ZERO_FILL}",
            f'sum by (job) (increase({SERVER}_count{{{NOT_ACTUATOR},{TIMEOUT_ERROR},http_response_status_code!~"408|504"}}{window}))'
            f" or {ZERO_FILL}",
        ),
    }


class PrometheusRangeSource:
    def __init__(
        self, base_url: str, range_seconds: int = 60, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self.queries = signal_queries(range_seconds)

    def series_of(self, signal: Signal) -> str:
        return " + ".join(self.queries[signal])

    def samples(self, signal: Signal, start: datetime, end: datetime, step: timedelta) -> list[Sample]:
        combined: dict[tuple[str, datetime], tuple[float, str | None]] = {}
        for query in self.queries[signal]:
            for (service, at), (value, resource) in parse_matrix(
                self._query_range(query, start, end, step)
            ).items():
                previous = combined.get((service, at))
                if previous is None:
                    combined[(service, at)] = (value, resource)
                else:
                    combined[(service, at)] = (previous[0] + value, previous[1])
        return [
            Sample(signal, service, at, value, resource)
            for (service, at), (value, resource) in sorted(combined.items())
        ]

    def _query_range(self, query: str, start: datetime, end: datetime, step: timedelta) -> Mapping[str, Any]:
        parameters = urllib.parse.urlencode(
            {"query": query, "start": start.timestamp(), "end": end.timestamp(), "step": step.total_seconds()}
        )
        with urllib.request.urlopen(  # noqa: S310 (설정된 Prometheus 주소만)
            f"{self._base_url}/api/v1/query_range?{parameters}", timeout=self._timeout
        ) as response:
            document = json.load(response)
        if document.get("status") != "success":
            raise ConnectionError(f"Prometheus 조회 실패: {document.get('error')}")
        return document


def parse_matrix(document: Mapping[str, Any]) -> dict[tuple[str, datetime], tuple[float, str | None]]:
    """(서비스, 시각) → (값, 자원 라벨). 같은 서비스·시각 여러 시계열 = 최대값."""
    samples: dict[tuple[str, datetime], tuple[float, str | None]] = {}
    for series in (document.get("data") or {}).get("result") or ():
        labels = series.get("metric") or {}
        service = labels.get("job")
        if not service:
            continue
        resource = labels.get("pool")
        for timestamp, text in series.get("values") or ():
            value = float(text)
            at = datetime.fromtimestamp(float(timestamp), UTC)
            previous = samples.get((service, at))
            if previous is None or (
                not math.isnan(value) and (math.isnan(previous[0]) or value > previous[0])
            ):
                samples[(service, at)] = (value, resource)
    return samples
