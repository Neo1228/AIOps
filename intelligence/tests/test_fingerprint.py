import pytest
from factories import ingest_fixture_runs, make_event
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.domain.fingerprint import (
    FingerprintMethod,
    fingerprint,
    normalize_message,
)


@pytest.mark.parametrize(
    ("message", "normalized"),
    [
        ("conversation_id=7fc1ffb3-ac2f-4285-a493-8848b90aeb0a done", "conversation_id=<uuid> done"),
        ("at 2026-11-27T14:01:03.606040699Z failed", "at <time> failed"),
        ("at 2026-11-27 14:01:03,606 failed", "at <time> failed"),
        ("expires 2026-11-27T14:01:03+09:00", "expires <time>"),
        ("trace 172643c0726df957fb547d356d678f45 span b0b1b2d4", "trace <hex> span <hex>"),
        ("duration_ms=2134 took 30046ms", "duration_ms=<num> took <num>ms"),
        ("latency 10.5 s", "latency <num>.<num> s"),
        ("172.26.0.8:43126", "<num>.<num>.<num>.<num>:<num>"),
    ],
)
def test_normalize_message_replaces_variable_values(message, normalized):
    assert normalize_message(message) == normalized


@pytest.mark.parametrize("text", ["via http2", "v1/chat/completions", "deadbeef", "failure=TIMED_OUT"])
def test_normalize_message_keeps_identifiers_when_digits_attach_to_letters_or_hex_lacks_digit(text):
    assert normalize_message(text) == text


def test_a1_differs_when_only_variable_values_differ():
    first = make_event(message="run_id=487a3fd5-c098-4375-9944-d9ebdd591ab5 duration_ms=2134")
    second = make_event(message="run_id=60cde3b6-0c92-481b-9fef-1046561c999c duration_ms=10566")

    assert fingerprint(first, FingerprintMethod.A1) != fingerprint(second, FingerprintMethod.A1)


def test_a1_includes_error_code_when_messages_match():
    timeout = make_event(error_code="UPSTREAM_TIMEOUT")
    unavailable = make_event(error_code="UPSTREAM_UNAVAILABLE")

    assert fingerprint(timeout, FingerprintMethod.A1) != fingerprint(unavailable, FingerprintMethod.A1)


def test_a2_matches_when_only_variable_values_differ():
    first = make_event(message="run_id=487a3fd5-c098-4375-9944-d9ebdd591ab5 duration_ms=2134")
    second = make_event(message="run_id=60cde3b6-0c92-481b-9fef-1046561c999c duration_ms=10566")

    assert fingerprint(first, FingerprintMethod.A2) == fingerprint(second, FingerprintMethod.A2)


def test_a2_location_differs_when_service_logger_or_exception_differs():
    base = make_event()
    other_service = make_event(service="agent-orchestrator")
    other_logger = make_event(logger="aiops.target.chat.Other")
    other_exception = make_event(exception_class="java.net.SocketTimeoutException")

    values = {
        fingerprint(event, FingerprintMethod.A2_LOCATION)
        for event in (base, other_service, other_logger, other_exception)
    }

    assert len(values) == 4
    assert fingerprint(base, FingerprintMethod.A2) == fingerprint(other_service, FingerprintMethod.A2)


def test_a2_location_matches_when_location_and_normalized_message_match():
    first = make_event(message="duration_ms=1", exception_class="x.TimeoutException")
    second = make_event(message="duration_ms=2", exception_class="x.TimeoutException")

    assert fingerprint(first, FingerprintMethod.A2_LOCATION) == fingerprint(
        second, FingerprintMethod.A2_LOCATION
    )


def _edge_events():
    """두 관측 run(하위 원인 서로 다름)의 엣지 서비스(chat-api) 오류 로그 각 2줄."""
    events = InMemoryEventRepository()
    ingest_fixture_runs(events)
    return [event for event in events.events.values() if event.service == "chat-api"]


def test_a1_gives_distinct_fingerprint_per_edge_log_line():
    edge = _edge_events()

    assert len(edge) == 4
    assert len({fingerprint(event, FingerprintMethod.A1) for event in edge}) == 4


def test_a2_collapses_edge_log_lines_of_different_downstream_causes_into_one():
    edge = _edge_events()

    assert {event.run_id for event in edge} == {"r-fixture-a", "r-fixture-b"}
    assert len({fingerprint(event, FingerprintMethod.A2) for event in edge}) == 1
    assert len({fingerprint(event, FingerprintMethod.A2_LOCATION) for event in edge}) == 1
