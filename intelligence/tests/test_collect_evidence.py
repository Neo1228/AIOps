import contextlib
from datetime import timedelta

from factories import T0, TickingClock, make_event, make_run
from in_memory_evidence import FixedMetricSnapshotSource, FixedTraceSource, InMemoryEvidenceRepository
from in_memory_ingestion import InMemoryEventRepository
from otlp_fixtures import pool_timeout_trace, provider_latency_trace

from incident_intelligence.evidence.adapters.otlp_trace_file import spans_of_document
from incident_intelligence.evidence.adapters.prometheus_snapshot_directory import parse_exposition
from incident_intelligence.evidence.application.collect_evidence import CollectEvidence
from incident_intelligence.evidence.domain.evidence import EvidenceKind, RootCauseCandidate, TraceLink
from incident_intelligence.evidence.domain.metric import MetricSnapshot
from incident_intelligence.evidence.domain.trace import TraceIndex
from incident_intelligence.ingestion.domain.event import ErrorCategory

PROVIDER_TRACE = "0971d5eace0748ccf10549bde9f74173"
POOL_TRACE = "e69b0a83e6f93594d8cbbd7f4a0b050b"
POOL = 'hikaricp_connections_pending{pool="usage-db"} 6'


def _index() -> TraceIndex:
    documents = provider_latency_trace(PROVIDER_TRACE, T0) + pool_timeout_trace(
        POOL_TRACE, T0 + timedelta(seconds=1)
    )
    return TraceIndex(span for item in documents for span in spans_of_document(item))


def _snapshots() -> list[MetricSnapshot]:
    return [
        MetricSnapshot(
            "usage-service",
            boundary,
            T0 + timedelta(seconds=10 * boundary),
            f"metrics/b{boundary}-usage-service.prom",
            parse_exposition([text]),
        )
        for boundary, text in enumerate(["", POOL])
    ]


class Fixture:
    def __init__(self) -> None:
        self.events = InMemoryEventRepository()
        self.evidence = InMemoryEvidenceRepository()
        self.use_case = CollectEvidence(
            events=self.events,
            traces=FixedTraceSource({"r-1": _index()}),
            metrics=FixedMetricSnapshotSource({"r-1": _snapshots()}),
            evidence=self.evidence,
            transaction=contextlib.nullcontext,
            clock=TickingClock(),
            timer=iter(range(0, 10_000)).__next__,
        )


def test_collect_evidence_links_events_to_trace_candidates_and_falls_back_to_metrics():
    fixture = Fixture()
    fixture.events.save_run(make_run("r-1", 0))
    log_event = make_event(
        "r-1", "logs/chat-api.log:2", observed_at=T0 + timedelta(seconds=10), trace_id=PROVIDER_TRACE
    )
    load_event = make_event(
        "r-1",
        "load.jsonl:3",
        "http_response status=504",
        service="load-generator",
        observed_at=T0 + timedelta(seconds=1, milliseconds=2),
        http_status=504,
    )
    missing = make_event(
        "r-1",
        "logs/chat-api.log:9",
        observed_at=T0 + timedelta(seconds=5),
        trace_id="41fb0198e091b8c6059980a6df406e08",
    )
    fixture.events.add_events([log_event, load_event, missing])

    report = fixture.use_case.execute("r-1")

    evidences = fixture.evidence.list_run("r-1")
    traced = evidences[log_event.event_id]
    assert traced.kind is EvidenceKind.TRACE
    assert traced.candidate == RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
    assert traced.trace_link is TraceLink.EVENT_TRACE_ID
    assert traced.span_ids[0] == "aa00000000000001"
    matched = evidences[load_event.event_id]
    assert matched.trace_id == POOL_TRACE
    assert matched.trace_link is TraceLink.EDGE_SPAN_TIME_MATCH
    assert matched.candidate == RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "http_500")
    fallback = evidences[missing.event_id]
    assert fallback.kind is EvidenceKind.METRIC
    assert fallback.absence_reason == "trace_not_found"
    assert fallback.candidate == RootCauseCandidate(
        "usage-service", "db.client.connection pool=usage-db", "saturation"
    )
    assert fallback.metric_signals[0].location == "metrics/b1-usage-service.prom"
    assert report.kinds == {EvidenceKind.TRACE: 2, EvidenceKind.METRIC: 1}
    assert report.time_matched == 1
    assert report.traces == 2
    assert all(evidence.processing_ms > 0 for evidence in evidences.values())


def test_collect_evidence_records_absence_reason_without_trace_file_and_metrics():
    fixture = Fixture()
    fixture.events.save_run(make_run("r-2", 5))
    load_event = make_event(
        "r-2", "load.jsonl:1", "http_response status=504", service="load-generator", http_status=504
    )
    untraced = make_event("r-2", "logs/usage-service.log:1", trace_id=None)
    fixture.events.add_events([load_event, untraced])

    report = fixture.use_case.execute("r-2")

    evidences = fixture.evidence.list_run("r-2")
    assert {e.absence_reason for e in evidences.values()} == {
        "trace_file_absent; no_metric_signal",
        "event_without_trace_id; no_metric_signal",
    }
    assert all(e.kind is EvidenceKind.NONE and e.candidate is None for e in evidences.values())
    assert report.traces is None


def test_collect_evidence_replaces_previous_run_evidence():
    fixture = Fixture()
    fixture.events.save_run(make_run("r-1", 0))
    fixture.events.add_events(
        [
            make_event(
                "r-1",
                "load.jsonl:9",
                "http_response status=400",
                "INVALID_MESSAGE",
                ErrorCategory.POLICY_REJECTION,
                service="load-generator",
                observed_at=T0 + timedelta(seconds=30),
                http_status=400,
            )
        ]
    )

    fixture.use_case.execute("r-1")
    fixture.use_case.execute("r-1")

    (evidence,) = fixture.evidence.list_run("r-1").values()
    assert evidence.absence_reason == "edge_span_unmatched"
    assert evidence.kind is EvidenceKind.METRIC
