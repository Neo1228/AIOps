from datetime import UTC, datetime
from uuid import uuid4

import pytest

from incident_intelligence.ingestion.domain.event import ErrorCategory
from incident_intelligence.ingestion.domain.log_line import ServiceLogEntry
from incident_intelligence.ingestion.domain.selection import (
    LOAD_GENERATOR_SERVICE,
    category_of,
    event_from_load_record,
    event_from_log_entry,
    exception_class_of,
    is_error_log,
    is_error_response,
)

COLLECTED = datetime(2026, 11, 27, 14, 0, tzinfo=UTC)


def entry(**fields) -> ServiceLogEntry:
    return ServiceLogEntry(service="usage-service", collected_at=COLLECTED, fields=fields)


@pytest.mark.parametrize(
    ("level", "error_code", "selected"),
    [
        ("WARN", None, True),
        ("ERROR", None, True),
        ("warning", None, True),
        ("INFO", "UPSTREAM_TIMEOUT", True),
        ("INFO", None, False),
        ("DEBUG", "", False),
        (None, None, False),
    ],
)
def test_is_error_log_selects_when_level_is_warn_or_error_or_code_present(level, error_code, selected):
    assert is_error_log(level, error_code) is selected


@pytest.mark.parametrize(
    ("status", "error_code", "selected"),
    [(201, None, False), (400, "INVALID_MESSAGE", True), (504, None, True), (None, "CLIENT_TIMEOUT", True)],
)
def test_is_error_response_selects_when_status_at_least_400_or_code_present(status, error_code, selected):
    assert is_error_response(status, error_code) is selected


@pytest.mark.parametrize(
    ("error_code", "status", "category"),
    [
        ("INVALID_MESSAGE", 400, ErrorCategory.POLICY_REJECTION),
        ("AGENT_NOT_FOUND", 404, ErrorCategory.POLICY_REJECTION),
        ("UPSTREAM_TIMEOUT", 504, ErrorCategory.SYSTEM_FAILURE),
        (None, 503, ErrorCategory.SYSTEM_FAILURE),
        ("QUOTA_EXCEEDED", None, ErrorCategory.POLICY_REJECTION),
        ("OUTCOME_UNRESOLVED", None, ErrorCategory.SYSTEM_FAILURE),
        ("CLIENT_TIMEOUT", None, None),
        (None, None, None),
    ],
)
def test_category_of_prefers_http_status_then_code_catalog(error_code, status, category):
    assert category_of(error_code, status) is category


@pytest.mark.parametrize(
    ("fields", "exception"),
    [
        (
            {"exception": "org.springframework.transaction.CannotCreateTransactionException: Could not open"},
            "org.springframework.transaction.CannotCreateTransactionException",
        ),
        (
            {
                "stack_trace": "org.springframework.jdbc.CannotGetJdbcConnectionException: Failed\n\tat x.y(Z.java:1)"
            },
            "org.springframework.jdbc.CannotGetJdbcConnectionException",
        ),
        (
            {"message": "event=db_access_failed exception=java.sql.SQLTransientConnectionException: timeout"},
            "java.sql.SQLTransientConnectionException",
        ),
        ({"message": "quota reservation expiry failed (TimeoutError)"}, "TimeoutError"),
        ({"message": "Health contributor took 30046ms to respond"}, None),
    ],
)
def test_exception_class_of_reads_exception_fields_then_message(fields, exception):
    assert exception_class_of(fields) == exception


def test_event_from_log_entry_maps_fields_when_entry_is_error():
    log = entry(
        **{
            "@timestamp": "2026-11-27T14:01:31.599838125Z",
            "message": "event=db_access_failed exception=org.example.PoolTimeoutException: x",
            "logger_name": "aiops.target.usage.web.UsageServiceProblemExceptionHandler",
            "level": "WARN",
            "trace_id": "172643c0726df957fb547d356d678f45",
        }
    )

    event = event_from_log_entry(log, "r-1", "logs/usage-service.log:7", uuid4)

    assert event is not None
    assert event.run_id == "r-1"
    assert event.source == "logs/usage-service.log:7"
    assert event.service == "usage-service"
    assert event.observed_at == datetime(2026, 11, 27, 14, 1, 31, 599838, tzinfo=UTC)
    assert event.level == "WARN"
    assert event.logger == "aiops.target.usage.web.UsageServiceProblemExceptionHandler"
    assert event.trace_id == "172643c0726df957fb547d356d678f45"
    assert event.exception_class == "org.example.PoolTimeoutException"
    assert event.error_code is None
    assert event.category is None


def test_event_from_log_entry_uses_collection_time_when_timestamp_field_missing():
    event = event_from_log_entry(entry(message="m", level="ERROR"), "r-1", "logs/a.log:1", uuid4)

    assert event is not None
    assert event.observed_at == COLLECTED


def test_event_from_log_entry_returns_none_when_entry_is_not_error():
    assert event_from_log_entry(entry(message="ok", level="INFO"), "r-1", "logs/a.log:1", uuid4) is None


def test_event_from_load_record_builds_edge_event_when_status_is_error():
    record = {"ts": "2026-11-27T14:01:01.441+00:00", "status": 504, "error_code": "UPSTREAM_TIMEOUT"}

    event = event_from_load_record(record, "r-1", "load.jsonl:31", uuid4)

    assert event is not None
    assert event.service == LOAD_GENERATOR_SERVICE
    assert event.http_status == 504
    assert event.message == "http_response status=504"
    assert event.category is ErrorCategory.SYSTEM_FAILURE


def test_event_from_load_record_returns_none_when_response_succeeded():
    record = {"ts": "2026-11-27T14:01:01.441+00:00", "status": 201, "error_code": None}

    assert event_from_load_record(record, "r-1", "load.jsonl:1", uuid4) is None


def test_event_from_load_record_keeps_client_failure_when_status_missing():
    record = {"ts": "2026-11-27T14:01:01.441+00:00", "status": None, "error_code": "CLIENT_TIMEOUT"}

    event = event_from_load_record(record, "r-1", "load.jsonl:2", uuid4)

    assert event is not None
    assert event.http_status is None
    assert event.category is None
    assert event.message == "http_response no_status"
