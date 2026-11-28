from datetime import timedelta

import pytest
from factories import T0
from otlp_fixtures import CLIENT, INTERNAL, SERVER, document, pool_timeout_trace, provider_latency_trace, span

from incident_intelligence.evidence.adapters.otlp_trace_file import spans_of_document
from incident_intelligence.evidence.domain.evidence import RootCauseCandidate
from incident_intelligence.evidence.domain.trace import (
    Span,
    TraceIndex,
    error_type_of,
    find_root_cause,
    normalize_path,
)

TRACE = "0971d5eace0748ccf10549bde9f74173"


def _spans(documents) -> list[Span]:
    return [parsed for item in documents for parsed in spans_of_document(item)]


def test_find_root_cause_descends_from_deepest_error_to_slow_reattached_callee():
    finding = find_root_cause(_spans(provider_latency_trace(TRACE, T0)))

    assert finding is not None
    assert finding.candidate == RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout")
    assert finding.reattached_spans == 1
    assert [step.service for step in finding.path] == [
        "chat-api",
        "chat-api",
        "agent-orchestrator",
        "agent-orchestrator",
        "agent-orchestrator",
        "agent-orchestrator",
        "llm-gateway",
        "llm-provider",
    ]
    assert finding.path[0].span_id == "aa00000000000001"
    assert finding.path[-1].duration_ms == 20_500.0


def test_find_root_cause_selects_deepest_error_span_when_children_are_fast():
    finding = find_root_cause(_spans(pool_timeout_trace(TRACE, T0)))

    assert finding is not None
    assert finding.candidate == RootCauseCandidate("usage-service", "POST /v1/quota-reservations", "http_500")
    assert finding.path[-1].error


def test_find_root_cause_attributes_failed_leaf_client_call_to_peer_service():
    documents = [
        document(
            "agent-orchestrator",
            span(
                TRACE,
                "c000000000000001",
                None,
                "POST /v1/agent-runs",
                SERVER,
                T0,
                2_100,
                error=True,
                attributes={
                    "http.request.method": "POST",
                    "http.route": "/v1/agent-runs",
                    "http.response.status_code": 504,
                },
            ),
            span(
                TRACE,
                "c000000000000002",
                "c000000000000001",
                "POST",
                CLIENT,
                T0 + timedelta(milliseconds=5),
                2_002,
                error=True,
                exception_type="java.net.http.HttpTimeoutException",
                attributes={
                    "http.request.method": "POST",
                    "server.address": "usage-service",
                    "url.full": "http://usage-service:8083/v1/quota-reservations/4f1c2d9e-1111-4222-8333-123456789abc/capture",
                    "error.type": "java.net.http.HttpTimeoutException",
                },
            ),
        )
    ]

    finding = find_root_cause(_spans(documents))

    assert finding is not None
    assert finding.candidate == RootCauseCandidate(
        "usage-service", "POST /v1/quota-reservations/{id}/capture", "timeout"
    )


def test_find_root_cause_without_error_follows_dominant_latency_and_inherits_operation():
    documents = [
        document(
            "llm-provider",
            span(
                TRACE,
                "d000000000000001",
                None,
                "POST /v1/chat/completions",
                SERVER,
                T0,
                9_000,
                attributes={"http.method": "POST", "http.route": "/v1/chat/completions"},
            ),
            span(
                TRACE,
                "d000000000000002",
                "d000000000000001",
                "inject delay",
                INTERNAL,
                T0 + timedelta(milliseconds=1),
                8_000,
            ),
            span(
                TRACE,
                "d000000000000003",
                "d000000000000001",
                "SELECT 1",
                CLIENT,
                T0,
                2,
                attributes={"db.query.summary": "SELECT model"},
            ),
        )
    ]

    finding = find_root_cause(_spans(documents))

    assert finding is not None
    assert finding.candidate == RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "latency")
    assert [step.span_id for step in finding.path] == ["d000000000000001", "d000000000000002"]


def test_find_root_cause_stops_descent_when_no_child_dominates():
    documents = [
        document(
            "chat-api",
            span(
                TRACE,
                "e000000000000001",
                None,
                "GET /v1/conversations",
                SERVER,
                T0,
                1_000,
                error=True,
                attributes={
                    "http.request.method": "GET",
                    "http.route": "/v1/conversations",
                    "http.response.status_code": 500,
                },
            ),
            span(
                TRACE,
                "e000000000000002",
                "e000000000000001",
                "SELECT conversation",
                CLIENT,
                T0,
                300,
                attributes={"db.query.summary": "SELECT conversation"},
            ),
        )
    ]

    finding = find_root_cause(_spans(documents))

    assert finding is not None
    assert finding.candidate == RootCauseCandidate("chat-api", "GET /v1/conversations", "http_500")


def test_find_root_cause_returns_none_for_empty_trace():
    assert find_root_cause([]) is None


@pytest.mark.parametrize(
    ("attributes", "message", "exception", "expected"),
    [
        ({"http.response.status_code": "504"}, "", None, "timeout"),
        ({}, "ReadTimeout: ", None, "timeout"),
        ({"error.type": "UPSTREAM_TIMEOUT"}, "", None, "timeout"),
        ({}, "", "java.net.http.HttpTimeoutException", "timeout"),
        ({"error.type": "aiops.target.agent.AgentNotFoundException"}, "", None, "AgentNotFoundException"),
        ({"http.response.status_code": "500", "error.type": "500"}, "", None, "http_500"),
        ({}, "", None, "error"),
    ],
)
def test_error_type_of_classifies_status_and_exception_attributes(attributes, message, exception, expected):
    raw = Span(
        TRACE,
        "f000000000000001",
        None,
        "svc",
        "op",
        SERVER,
        0,
        1,
        2,
        message,
        attributes,
        (exception,) if exception else (),
    )

    assert error_type_of(raw) == expected


def test_normalize_path_replaces_variable_segments():
    assert normalize_path("/v1/runs/123/steps/4f1c2d9e-1111-4222-8333-123456789abc/a1b2c3d4e5") == (
        "/v1/runs/{id}/steps/{id}/{id}"
    )


def _index() -> TraceIndex:
    return TraceIndex(
        _spans(
            provider_latency_trace(TRACE, T0)
            + pool_timeout_trace("e69b0a83e6f93594d8cbbd7f4a0b050b", T0 + timedelta(seconds=1))
        )
    )


def test_trace_index_matches_edge_record_by_start_time_and_status():
    index = _index()

    assert index.match_edge(T0 + timedelta(milliseconds=3), 504).trace_id == TRACE
    assert (
        index.match_edge(T0 + timedelta(milliseconds=998), 504).trace_id == "e69b0a83e6f93594d8cbbd7f4a0b050b"
    )


def test_trace_index_reports_unmatched_edge_record_when_status_or_time_differs():
    index = _index()

    assert index.match_edge(T0 + timedelta(milliseconds=3), 201).reason == "edge_span_unmatched"
    assert index.match_edge(T0 + timedelta(milliseconds=500), 504).reason == "edge_span_unmatched"


def test_trace_index_reports_ambiguous_edge_record_when_two_entries_are_equally_close():
    index = TraceIndex(
        _spans(
            provider_latency_trace(TRACE, T0)
            + pool_timeout_trace("e69b0a83e6f93594d8cbbd7f4a0b050b", T0 + timedelta(milliseconds=4))
        )
    )

    match = index.match_edge(T0 + timedelta(milliseconds=2), 504)

    assert match.trace_id is None
    assert match.reason == "edge_span_ambiguous"
