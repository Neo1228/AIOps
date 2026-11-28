"""`experiments/runs/<run_id>/traces.jsonl.gz` 읽기 (읽기 전용, 스트리밍).

형식: OpenTelemetry Collector file exporter의 OTLP JSON. 1줄 = `{"resourceSpans": [...]}`
(<https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding>). 속성 값은 문자열로 정규화
(`stringValue`·`intValue`·`doubleValue`·`boolValue`), 배열·객체 값은 JSON 문자열.
"""

import gzip
import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from incident_intelligence.evidence.domain.trace import Span, TraceIndex

TRACE_FILE = "traces.jsonl.gz"
UNKNOWN_SERVICE = "unknown_service"


class OtlpTraceFileReader:
    def __init__(self, runs_dir: Path) -> None:
        self._runs_dir = runs_dir

    def read_traces(self, run_id: str) -> TraceIndex | None:
        path = self._runs_dir / run_id / TRACE_FILE
        if not path.is_file():
            return None
        return TraceIndex(read_spans(path))


def read_spans(path: Path) -> Iterator[Span]:
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(document, dict):
                yield from spans_of_document(document)


def spans_of_document(document: Mapping[str, Any]) -> Iterator[Span]:
    for resource_spans in document.get("resourceSpans") or ():
        resource = attributes_of((resource_spans.get("resource") or {}).get("attributes"))
        service = resource.get("service.name") or UNKNOWN_SERVICE
        for scope_spans in resource_spans.get("scopeSpans") or ():
            for raw in scope_spans.get("spans") or ():
                span = _span(raw, service)
                if span is not None:
                    yield span


def _span(raw: Mapping[str, Any], service: str) -> Span | None:
    trace_id = raw.get("traceId")
    span_id = raw.get("spanId")
    if not trace_id or not span_id:
        return None
    status = raw.get("status") or {}
    exception_types = tuple(
        value
        for event in raw.get("events") or ()
        if event.get("name") == "exception"
        and (value := attributes_of(event.get("attributes")).get("exception.type"))
    )
    return Span(
        trace_id=str(trace_id),
        span_id=str(span_id),
        parent_span_id=str(raw["parentSpanId"]) if raw.get("parentSpanId") else None,
        service=service,
        name=str(raw.get("name") or ""),
        kind=_int(raw.get("kind")),
        start_ns=_int(raw.get("startTimeUnixNano")),
        end_ns=_int(raw.get("endTimeUnixNano")),
        status_code=_int(status.get("code")),
        status_message=str(status.get("message") or ""),
        attributes=attributes_of(raw.get("attributes")),
        exception_types=exception_types,
    )


def attributes_of(items: Any) -> dict[str, str]:
    values: dict[str, str] = {}
    for item in items or ():
        key = item.get("key")
        value = item.get("value") or {}
        if not key or not value:
            continue
        kind, content = next(iter(value.items()))
        values[str(key)] = (
            json.dumps(content, ensure_ascii=False, sort_keys=True)
            if kind in ("arrayValue", "kvlistValue")
            else str(content).lower()
            if kind == "boolValue"
            else str(content)
        )
    return values


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
