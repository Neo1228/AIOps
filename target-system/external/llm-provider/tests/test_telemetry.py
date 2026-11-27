from __future__ import annotations

from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from llm_provider.app import create_app
from llm_provider.faults import FaultState

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
CALLER_SPAN_ID = "b7ad6b7169203331"


def traced_client(settings, upstream, exporter: InMemorySpanExporter) -> TestClient:
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    app = create_app(settings, FaultState(seed=7), transport=upstream, tracer_provider=provider)
    return TestClient(app)


def test_server_and_upstream_spans_continue_incoming_trace(settings, upstream):
    exporter = InMemorySpanExporter()
    with traced_client(settings, upstream, exporter) as client:
        response = client.post(
            "/v1/chat/completions",
            json={"model": "aiops-chat-small", "messages": [{"role": "user", "content": "hi"}]},
            headers={"traceparent": f"00-{TRACE_ID}-{CALLER_SPAN_ID}-01"},
        )
    assert response.status_code == 200

    spans = exporter.get_finished_spans()
    server = next(s for s in spans if s.kind is SpanKind.SERVER)
    upstream_call = next(s for s in spans if s.kind is SpanKind.CLIENT)
    assert server.name == "POST /v1/chat/completions"
    assert format(server.context.trace_id, "032x") == TRACE_ID
    assert format(server.parent.span_id, "016x") == CALLER_SPAN_ID
    assert upstream_call.name == "POST"
    assert upstream_call.context.trace_id == server.context.trace_id
    # 업스트림 span은 서버 요청 처리 중 생성 → 서버 span 하위 (ASGI 내부 span 경유 가능)
    ids = {s.context.span_id: s for s in spans}
    parent = ids.get(upstream_call.parent.span_id)
    while parent is not None and parent.context.span_id != server.context.span_id:
        parent = ids.get(parent.parent.span_id) if parent.parent else None
    assert parent is server
    # 업스트림 요청에 traceparent 주입 (업스트림 span을 가리킴)
    sent = upstream.requests[-1].headers["traceparent"]
    assert sent.startswith(f"00-{TRACE_ID}-{format(upstream_call.context.span_id, '016x')}-")


def test_health_check_is_not_traced(settings, upstream):
    exporter = InMemorySpanExporter()
    with traced_client(settings, upstream, exporter) as client:
        assert client.get("/health").status_code == 200
    assert exporter.get_finished_spans() == ()
