from datetime import UTC, datetime

import pytest

from incident_intelligence.ingestion.domain.log_line import (
    parse_load_record,
    parse_service_log_line,
    parse_timestamp,
    service_of_container,
)


def test_parse_timestamp_truncates_nanoseconds_when_fraction_has_nine_digits():
    assert parse_timestamp("2026-11-27T14:01:03.606040699Z") == datetime(
        2026, 11, 27, 14, 1, 3, 606040, tzinfo=UTC
    )


def test_parse_timestamp_converts_to_utc_when_offset_present():
    assert parse_timestamp("2026-11-27T23:00:00.5+09:00") == datetime(
        2026, 11, 27, 14, 0, 0, 500000, tzinfo=UTC
    )


def test_parse_timestamp_assumes_utc_when_zone_missing():
    assert parse_timestamp("2026-11-27T14:00:00").tzinfo is UTC


@pytest.mark.parametrize(
    ("container", "service"),
    [("chat-api-1", "chat-api"), ("usage-service-12", "usage-service"), ("llm-provider", "llm-provider")],
)
def test_service_of_container_strips_replica_number_when_present(container, service):
    assert service_of_container(container) == service


def test_parse_service_log_line_reads_compose_prefix_and_json_body_when_line_is_json():
    line = 'chat-api-1  | 2026-11-27T14:01:03.608704753Z {"message":"m","level":"INFO"}\n'

    entry = parse_service_log_line(line, "fallback")

    assert entry is not None
    assert entry.service == "chat-api"
    assert entry.collected_at == datetime(2026, 11, 27, 14, 1, 3, 608704, tzinfo=UTC)
    assert entry.fields == {"message": "m", "level": "INFO"}


def test_parse_service_log_line_uses_default_service_when_prefix_missing():
    entry = parse_service_log_line('{"message":"m"}', "usage-service")

    assert entry is not None
    assert entry.service == "usage-service"
    assert entry.collected_at is None


@pytest.mark.parametrize(
    "line",
    [
        'llm-provider-1  | 2026-11-27T14:00:31.143405049Z INFO:     172.26.0.8:43126 - "POST /v1 HTTP/1.1" 200 OK',
        "chat-api-1  | 2026-11-27 12:36:20.123  INFO 1 --- [main] a.t.ChatApiApplication : Started",
        'chat-api-1  | 2026-11-27T14:00:31Z {"message": truncated',
        "chat-api-1  | 2026-11-27T14:00:31Z [1, 2]",
    ],
)
def test_parse_service_log_line_returns_none_when_body_is_not_json_object(line):
    assert parse_service_log_line(line, "chat-api") is None


def test_parse_load_record_returns_none_when_line_is_not_json_object():
    assert parse_load_record("not json") is None
    assert parse_load_record("[1]") is None
    assert parse_load_record('{"status": 504}') == {"status": 504}
