from __future__ import annotations

import asyncio
import io
import json
import logging
import logging.config
import sys
from collections.abc import Iterator

import httpx
import pytest
from conftest import RecordingUpstream, chat
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from llm_provider.app import create_app
from llm_provider.faults import FaultState
from llm_provider.structured_logging import (
    ACCESS_LOGGER,
    KEY_VALUES,
    AccessLogMiddleware,
    JsonLogFormatter,
    access_log_level_and_error_code,
    log_config,
)

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
CALLER_SPAN_ID = "b7ad6b7169203331"
JAVA_FIELDS = {"@timestamp", "@version", "message", "logger_name", "thread_name", "level", "level_value"}


@pytest.fixture
def access_lines() -> Iterator[io.StringIO]:
    """접근 로거 출력(JSON 포맷터 적용) 기록."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    logger = logging.getLogger(ACCESS_LOGGER)
    previous_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield stream
    logger.removeHandler(handler)
    logger.setLevel(previous_level)


def documents(stream: io.StringIO) -> list[dict]:
    lines = stream.getvalue().splitlines()
    return [json.loads(line) for line in lines]


def test_formatter_writes_java_field_names_on_one_line() -> None:
    record = logging.LogRecord(
        "llm_provider.test", logging.WARNING, __file__, 1, "upstream %s", ("slow",), None
    )
    setattr(record, KEY_VALUES, {"event": "upstream_call_failed", "error_code": "UPSTREAM_TIMEOUT"})

    line = JsonLogFormatter().format(record)

    assert "\n" not in line
    document = json.loads(line)
    assert JAVA_FIELDS <= document.keys()
    assert document["level"] == "WARN"
    assert document["level_value"] == 30000
    assert document["logger_name"] == "llm_provider.test"
    assert document["message"] == "upstream slow"
    assert document["@timestamp"].endswith("Z")
    assert document["event"] == "upstream_call_failed"
    assert document["error_code"] == "UPSTREAM_TIMEOUT"
    assert "trace_id" not in document


def test_formatter_keeps_stack_trace_on_one_line() -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = logging.LogRecord(
            "uvicorn.error", logging.ERROR, __file__, 1, "Exception in ASGI application", (), None
        )
        record.exc_info = sys.exc_info()

    line = JsonLogFormatter().format(record)

    assert "\n" not in line
    document = json.loads(line)
    assert document["level"] == "ERROR"
    assert document["level_value"] == 40000
    assert "RuntimeError: boom" in document["stack_trace"]


@pytest.mark.parametrize(
    ("status", "level", "error_code"),
    [
        (200, logging.INFO, None),
        (404, logging.INFO, None),
        (500, logging.ERROR, "INTERNAL_ERROR"),
        (502, logging.WARNING, "UPSTREAM_UNAVAILABLE"),
        (503, logging.WARNING, "UPSTREAM_UNAVAILABLE"),
        (504, logging.WARNING, "UPSTREAM_TIMEOUT"),
    ],
)
def test_access_log_level_and_error_code_follow_status(
    status: int, level: int, error_code: str | None
) -> None:
    assert access_log_level_and_error_code(status) == (level, error_code)


def test_access_log_records_method_path_status_and_duration(
    client: TestClient, access_lines: io.StringIO
) -> None:
    assert chat(client).status_code == 200

    [document] = documents(access_lines)
    assert JAVA_FIELDS <= document.keys()
    assert document["level"] == "INFO"
    assert document["logger_name"] == ACCESS_LOGGER
    assert document["event"] == "http_request_completed"
    assert document["http.request.method"] == "POST"
    assert document["url.path"] == "/v1/chat/completions"
    assert document["http.response.status_code"] == 200
    assert isinstance(document["duration_ms"], int)
    assert "error_code" not in document


def test_access_log_is_warn_with_error_code_when_upstream_times_out(
    client: TestClient, upstream: RecordingUpstream, access_lines: io.StringIO
) -> None:
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    upstream.handler = time_out
    assert chat(client).status_code == 504

    [document] = documents(access_lines)
    assert document["level"] == "WARN"
    assert document["level_value"] == 30000
    assert document["http.response.status_code"] == 504
    assert document["error_code"] == "UPSTREAM_TIMEOUT"


def test_access_log_omits_fault_names_when_response_is_dropped(
    client: TestClient, access_lines: io.StringIO
) -> None:
    client.put("/admin/faults", json={"drop_response_rate": 1.0, "ttl_seconds": 30})
    assert chat(client).status_code == 504

    lines = access_lines.getvalue()
    [document] = documents(access_lines)
    assert document["error_code"] == "UPSTREAM_TIMEOUT"
    assert "drop" not in lines
    assert "fault" not in lines


def test_health_and_admin_requests_are_not_access_logged(
    client: TestClient, access_lines: io.StringIO
) -> None:
    client.get("/health")
    client.get("/health/upstream")
    client.put("/admin/faults", json={"latency_ms": 10, "ttl_seconds": 30})
    client.get("/admin/faults")
    client.delete("/admin/faults")

    assert documents(access_lines) == []


def test_access_log_carries_server_span_trace_context(settings, upstream, access_lines: io.StringIO) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = create_app(settings, FaultState(seed=7), transport=upstream, tracer_provider=provider)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "aiops-chat-small", "messages": [{"role": "user", "content": "hi"}]},
            headers={"traceparent": f"00-{TRACE_ID}-{CALLER_SPAN_ID}-01"},
        )
    assert response.status_code == 200

    [document] = documents(access_lines)
    server = next(s for s in exporter.get_finished_spans() if s.kind is SpanKind.SERVER)
    assert document["trace_id"] == TRACE_ID
    assert document["span_id"] == format(server.context.span_id, "016x")
    assert document["trace_flags"] == "01"


def test_log_config_routes_uvicorn_logs_to_json_and_disables_plain_access_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        logging.config.dictConfig(log_config("INFO"))
        logging.getLogger("uvicorn.error").info("Started server process [%d]", 1)
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/", "1.1", 200
        )
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    document = json.loads(lines[0])
    assert document["logger_name"] == "uvicorn.error"
    assert document["message"] == "Started server process [1]"
    assert document["level"] == "INFO"


def test_access_log_records_499_when_request_is_cancelled_before_response(access_lines: io.StringIO) -> None:
    async def cancelled_app(scope, receive, send) -> None:
        raise asyncio.CancelledError

    middleware = AccessLogMiddleware(cancelled_app)
    scope = {"type": "http", "method": "POST", "path": "/v1/chat/completions"}

    async def call() -> None:
        await middleware(scope, None, None)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(call())

    [document] = documents(access_lines)
    assert document["http.response.status_code"] == 499
    assert document["level"] == "INFO"
    assert "error_code" not in document


def test_access_log_records_serving_provider(client: TestClient, access_lines: io.StringIO) -> None:
    chat(client)
    document = documents(access_lines)[-1]
    assert document["provider"] == "ollama"
    assert document["http.response.status_code"] == 200
