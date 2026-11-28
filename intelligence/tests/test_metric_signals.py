import gzip
import json
from datetime import timedelta

from factories import T0

from incident_intelligence.evidence.adapters.prometheus_snapshot_directory import (
    PrometheusSnapshotDirectory,
    parse_exposition,
)
from incident_intelligence.evidence.domain.evidence import RootCauseCandidate
from incident_intelligence.evidence.domain.metric import (
    MetricSnapshot,
    MetricTimeline,
    SignalKind,
    candidate_of,
    detect_signals,
)

QUOTA = 'http_route="/v1/quota-reservations",http_request_method="POST"'


def _snapshot(service: str, boundary: int, text: str) -> MetricSnapshot:
    return MetricSnapshot(
        service,
        boundary,
        T0 + timedelta(seconds=10 * boundary),
        f"metrics/b{boundary}-{service}.prom",
        parse_exposition(text.splitlines()),
    )


def _histogram(route: str, buckets: dict[str, int], status: str = "201") -> str:
    labels = f'http_request_method="POST",http_response_status_code="{status}",http_route="{route}"'
    return "\n".join(
        f'http_server_request_duration_seconds_bucket{{{labels},le="{le}"}} {count}'
        for le, count in buckets.items()
    )


def test_parse_exposition_reads_labels_and_skips_comments_and_nan():
    samples = parse_exposition(
        [
            "# TYPE hikaricp_connections_pending gauge",
            'hikaricp_connections_pending{application="usage-service",pool="usage-db"} 3.0',
            'jvm_gc_pause_seconds_max{action="end of minor GC"} NaN',
            "process_uptime_seconds 12.5 1700000000000",
        ]
    )

    assert samples == {
        ("hikaricp_connections_pending", (("application", "usage-service"), ("pool", "usage-db"))): 3.0,
        ("process_uptime_seconds", ()): 12.5,
    }


def test_detect_signals_reports_pool_timeouts_server_errors_and_client_timeouts():
    before = _snapshot(
        "usage-service",
        1,
        f'hikaricp_connections_timeout_total{{pool="usage-db"}} 4\n'
        f'http_server_request_duration_seconds_count{{{QUOTA},http_response_status_code="500"}} 10\n'
        'http_server_request_duration_seconds_count{http_route="/actuator/health",http_request_method="GET",'
        'http_response_status_code="503"} 1\n'
        'gen_ai_client_inference_duration_seconds_count{error_type="UPSTREAM_TIMEOUT",gen_ai_operation_name="chat"} 2',
    )
    after = _snapshot(
        "usage-service",
        2,
        f'hikaricp_connections_timeout_total{{pool="usage-db"}} 9\n'
        f'hikaricp_connections_pending{{pool="usage-db"}} 7\n'
        f'http_server_request_duration_seconds_count{{{QUOTA},http_response_status_code="500"}} 13\n'
        'http_server_request_duration_seconds_count{http_route="/actuator/health",http_request_method="GET",'
        'http_response_status_code="503"} 4\n'
        'gen_ai_client_inference_duration_seconds_count{error_type="UPSTREAM_TIMEOUT",gen_ai_operation_name="chat"} 5',
    )

    signals = {(s.kind, s.operation, s.error_type, s.value) for s in detect_signals(before, after)}

    assert signals == {
        (SignalKind.POOL_SATURATION, "db.client.connection pool=usage-db", "timeout", 5.0),
        (SignalKind.SERVER_ERROR, "POST /v1/quota-reservations", "http_500", 3.0),
        (SignalKind.CLIENT_TIMEOUT, "chat", "timeout", 3.0),
    }


def test_detect_signals_reports_pending_connections_without_timeouts_and_counter_reset():
    before = _snapshot(
        "usage-service",
        1,
        'http_server_request_duration_seconds_count{http_route="/v1/a",'
        'http_request_method="GET",http_response_status_code="504"} 40',
    )
    after = _snapshot(
        "usage-service",
        2,
        'hikaricp_connections_pending{pool="usage-db"} 2\n'
        'http_server_request_duration_seconds_count{http_route="/v1/a",http_request_method="GET",'
        'http_response_status_code="504"} 3',
    )

    signals = {(s.kind, s.error_type, s.value) for s in detect_signals(before, after)}

    assert signals == {
        (SignalKind.POOL_SATURATION, "saturation", 2.0),
        (SignalKind.SERVER_ERROR, "timeout", 3.0),
    }


def test_detect_signals_reports_latency_shift_against_first_interval():
    fast = {"0.1": 10, "1.0": 10, "30.0": 10, "+Inf": 10}
    slow = {"0.1": 10, "1.0": 11, "30.0": 30, "+Inf": 30}
    start = _snapshot("usage-service", 0, "")
    base_end = _snapshot("usage-service", 1, _histogram("/v1/quota-reservations", fast))
    shifted = _snapshot("usage-service", 2, _histogram("/v1/quota-reservations", slow))

    signals = detect_signals(base_end, shifted, (start, base_end))

    assert [(s.kind, s.operation, s.value) for s in signals] == [
        (SignalKind.LATENCY_SHIFT, "POST /v1/quota-reservations", 30.0)
    ]
    assert detect_signals(start, base_end, (start, base_end)) == []


def test_candidate_of_prefers_saturation_over_timeouts_and_errors():
    before = _snapshot("agent-orchestrator", 1, "")
    after = _snapshot(
        "agent-orchestrator",
        2,
        'gen_ai_client_inference_duration_seconds_count{error_type="UPSTREAM_TIMEOUT",gen_ai_operation_name="chat"} 9',
    )
    pool_before = _snapshot("usage-service", 1, "")
    pool_after = _snapshot("usage-service", 2, 'hikaricp_connections_pending{pool="usage-db"} 1')

    signals = detect_signals(before, after) + detect_signals(pool_before, pool_after)

    assert candidate_of(signals) == RootCauseCandidate(
        "usage-service", "db.client.connection pool=usage-db", "saturation"
    )
    assert candidate_of(detect_signals(before, after)) == RootCauseCandidate(
        "agent-orchestrator", "chat", "timeout"
    )
    assert candidate_of([]) is None


def test_metric_timeline_returns_signals_of_event_interval_and_next_interval():
    snapshots = [
        _snapshot("usage-service", 0, ""),
        _snapshot("usage-service", 1, 'hikaricp_connections_pending{pool="p"} 1'),
        _snapshot("usage-service", 2, 'hikaricp_connections_pending{pool="p"} 0'),
        _snapshot("usage-service", 3, 'hikaricp_connections_pending{pool="p"} 4'),
    ]
    timeline = MetricTimeline.of(snapshots)

    assert [s.value for s in timeline.signals_near(T0 + timedelta(seconds=5))] == [1.0]
    assert [s.value for s in timeline.signals_near(T0 + timedelta(seconds=15))] == [4.0]
    assert [s.value for s in timeline.signals_near(T0 + timedelta(seconds=99))] == [4.0]


def test_snapshot_directory_reads_manifest_and_gzip_files(tmp_path):
    metrics = tmp_path / "r-1" / "metrics"
    metrics.mkdir(parents=True)
    with gzip.open(metrics / "b0-usage-service.prom.gz", "wt", encoding="utf-8") as handle:
        handle.write('hikaricp_connections_pending{pool="p"} 2\n')
    (metrics / "b1-usage-service.prom").write_text(
        'hikaricp_connections_pending{pool="p"} 0\n', encoding="utf-8"
    )
    (metrics / "snapshots.jsonl").write_text(
        "\n".join(
            json.dumps(entry)
            for entry in (
                {
                    "boundary": 0,
                    "service": "usage-service",
                    "ts": "2026-11-27T12:00:00Z",
                    "file": "b0-usage-service.prom.gz",
                },
                {
                    "boundary": 1,
                    "service": "usage-service",
                    "ts": "2026-11-27T12:00:10Z",
                    "file": "b1-usage-service.prom",
                },
                {
                    "boundary": 2,
                    "service": "usage-service",
                    "ts": "2026-11-27T12:00:20Z",
                    "file": "b2-usage-service.prom",
                },
                {
                    "boundary": 3,
                    "service": "usage-service",
                    "ts": "2026-11-27T12:00:30Z",
                    "error": "ReadTimeout",
                },
            )
        ),
        encoding="utf-8",
    )

    snapshots = PrometheusSnapshotDirectory(tmp_path).read_snapshots("r-1")

    assert [(s.boundary, s.location) for s in snapshots] == [
        (0, "metrics/b0-usage-service.prom.gz"),
        (1, "metrics/b1-usage-service.prom"),
    ]
    assert snapshots[0].samples[("hikaricp_connections_pending", (("pool", "p"),))] == 2.0
    assert PrometheusSnapshotDirectory(tmp_path).read_snapshots("r-absent") == []
