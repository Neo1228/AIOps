"""OTLP JSON trace 테스트 입력 (Collector file exporter 형식: 1줄 = `{"resourceSpans": [...]}`).

서비스·연산 이름은 target 구성과 같은 형태의 예시. 원인 후보 규칙은 이름에 의존하지 않음.
"""

import gzip
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SERVER, CLIENT, INTERNAL = 2, 3, 1
ERROR = 2


def _ns(moment: datetime) -> str:
    return str(int(moment.timestamp() * 1_000_000) * 1000)


def _value(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    return {"stringValue": str(value)}


def span(
    trace_id: str,
    span_id: str,
    parent: str | None,
    name: str,
    kind: int,
    start: datetime,
    duration_ms: float,
    *,
    error: bool = False,
    message: str = "",
    attributes: dict[str, Any] | None = None,
    exception_type: str | None = None,
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": kind,
        "startTimeUnixNano": _ns(start),
        "endTimeUnixNano": _ns(start + timedelta(milliseconds=duration_ms)),
        "attributes": [{"key": key, "value": _value(value)} for key, value in (attributes or {}).items()],
        "status": ({"code": ERROR, "message": message} if message else {"code": ERROR}) if error else {},
    }
    if parent:
        raw["parentSpanId"] = parent
    if exception_type:
        raw["events"] = [
            {
                "name": "exception",
                "attributes": [{"key": "exception.type", "value": {"stringValue": exception_type}}],
            }
        ]
    return raw


def document(service: str, *spans: dict[str, Any]) -> dict[str, Any]:
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
                "scopeSpans": [{"scope": {"name": "fixture"}, "spans": list(spans)}],
            }
        ]
    }


def write_traces(path: Path, documents: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for item in documents:
            handle.write(json.dumps(item) + "\n")
    return path


def _edge(trace_id: str, start: datetime, duration_ms: float, prefix: str) -> list[dict[str, Any]]:
    """chat-api 진입 SERVER span(504)과 agent-orchestrator 호출 CLIENT span."""
    return [
        span(
            trace_id,
            f"{prefix}00000000000001",
            None,
            "POST /v1/conversations/{conversation_id}/messages",
            SERVER,
            start,
            duration_ms,
            error=True,
            attributes={
                "http.request.method": "POST",
                "http.route": "/v1/conversations/{conversation_id}/messages",
                "http.response.status_code": 504,
                "error.type": "504",
            },
        ),
        span(
            trace_id,
            f"{prefix}00000000000002",
            f"{prefix}00000000000001",
            "POST",
            CLIENT,
            start + timedelta(milliseconds=5),
            duration_ms - 10,
            error=True,
            attributes={
                "http.request.method": "POST",
                "url.full": "http://agent-orchestrator:8081/v1/agent-runs",
                "server.address": "agent-orchestrator",
                "http.response.status_code": 504,
            },
        ),
    ]


def provider_latency_trace(trace_id: str, start: datetime, prefix: str = "aa") -> list[dict[str, Any]]:
    """게이트웨이 호출 timeout. 게이트웨이의 제공자 호출 span 누락, 제공자 SERVER span은 부모 없는 상태(재연결 대상)."""
    p = prefix
    orchestrator = document(
        "agent-orchestrator",
        span(
            trace_id,
            f"{p}00000000000003",
            f"{p}00000000000002",
            "POST /v1/agent-runs",
            SERVER,
            start + timedelta(milliseconds=8),
            10_080,
            error=True,
            attributes={
                "http.request.method": "POST",
                "http.route": "/v1/agent-runs",
                "http.response.status_code": 504,
            },
        ),
        span(
            trace_id,
            f"{p}00000000000004",
            f"{p}00000000000003",
            "invoke_agent assistant-plain",
            INTERNAL,
            start + timedelta(milliseconds=10),
            10_070,
            error=True,
            message="UPSTREAM_TIMEOUT",
            attributes={"gen_ai.operation.name": "invoke_agent", "error.type": "UPSTREAM_TIMEOUT"},
        ),
        span(
            trace_id,
            f"{p}00000000000005",
            f"{p}00000000000004",
            "SELECT agent_run",
            CLIENT,
            start + timedelta(milliseconds=11),
            1,
            attributes={"db.query.summary": "SELECT agent_run", "server.address": "postgres"},
        ),
        span(
            trace_id,
            f"{p}00000000000006",
            f"{p}00000000000004",
            "chat aiops-chat-small",
            CLIENT,
            start + timedelta(milliseconds=20),
            10_040,
            error=True,
            message="UPSTREAM_TIMEOUT",
            attributes={
                "gen_ai.operation.name": "chat",
                "server.service.name": "llm-gateway",
                "error.type": "UPSTREAM_TIMEOUT",
            },
        ),
        span(
            trace_id,
            f"{p}00000000000007",
            f"{p}00000000000006",
            "POST",
            CLIENT,
            start + timedelta(milliseconds=21),
            10_035,
            error=True,
            attributes={
                "http.request.method": "POST",
                "url.full": "http://llm-gateway:8082/v1/model-invocations",
                "server.address": "llm-gateway",
                "http.response.status_code": 504,
            },
        ),
    )
    gateway = document(
        "llm-gateway",
        span(
            trace_id,
            f"{p}00000000000008",
            f"{p}00000000000007",
            "POST /v1/model-invocations",
            SERVER,
            start + timedelta(milliseconds=23),
            10_030,
            error=True,
            attributes={
                "http.request.method": "POST",
                "http.route": "/v1/model-invocations",
                "http.response.status_code": 504,
            },
        ),
    )
    provider = document(
        "llm-provider",
        span(
            trace_id,
            f"{p}00000000000009",
            f"{p}0000000000000f",
            "POST /v1/chat/completions",
            SERVER,
            start + timedelta(milliseconds=30),
            20_500,
            attributes={"http.method": "POST", "http.route": "/v1/chat/completions", "http.status_code": 200},
        ),
        span(
            trace_id,
            f"{p}0000000000000a",
            f"{p}00000000000009",
            "POST /v1/chat/completions http send",
            INTERNAL,
            start + timedelta(milliseconds=20_520),
            1,
        ),
    )
    return [document("chat-api", *_edge(trace_id, start, 10_100, p)), orchestrator, gateway, provider]


def pool_timeout_trace(trace_id: str, start: datetime, prefix: str = "bb") -> list[dict[str, Any]]:
    """사용량 예약 호출 timeout. 호출 CLIENT span 누락, 사용량 서비스 SERVER span(500, 30초)은 부모 없는 상태."""
    p = prefix
    orchestrator = document(
        "agent-orchestrator",
        span(
            trace_id,
            f"{p}00000000000003",
            f"{p}00000000000002",
            "POST /v1/agent-runs",
            SERVER,
            start + timedelta(milliseconds=8),
            2_030,
            error=True,
            attributes={
                "http.request.method": "POST",
                "http.route": "/v1/agent-runs",
                "http.response.status_code": 504,
            },
        ),
        span(
            trace_id,
            f"{p}00000000000004",
            f"{p}00000000000003",
            "invoke_agent assistant-plain",
            INTERNAL,
            start + timedelta(milliseconds=10),
            2_020,
            error=True,
            message="UPSTREAM_TIMEOUT",
            attributes={"gen_ai.operation.name": "invoke_agent", "error.type": "UPSTREAM_TIMEOUT"},
        ),
    )
    usage = document(
        "usage-service",
        span(
            trace_id,
            f"{p}00000000000005",
            f"{p}0000000000000f",
            "POST /v1/quota-reservations",
            SERVER,
            start + timedelta(milliseconds=15),
            30_050,
            error=True,
            attributes={
                "http.request.method": "POST",
                "http.route": "/v1/quota-reservations",
                "http.response.status_code": 500,
                "error.type": "500",
            },
        ),
    )
    return [document("chat-api", *_edge(trace_id, start, 2_050, p)), orchestrator, usage]
