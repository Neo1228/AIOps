"""trace 계측 (ADR-0011): FastAPI 서버 span, httpx 업스트림 호출 span, W3C traceparent 수신·전파.

- 내보내기: 환경 변수 `OTEL_EXPORTER_OTLP_ENDPOINT` 설정 시에만 OTLP(HTTP) 전송. 미설정 시 span 미기록(no-op)
- 서비스 이름: `OTEL_SERVICE_NAME`, 기본값 `llm-provider`
- 제외: `/health`, `/health/upstream`(헬스체크), `/admin/*`(장애 주입 Admin API, 분석 입력의 정답 누설 방지)
"""

from __future__ import annotations

import os

import httpx
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

DEFAULT_SERVICE_NAME = "llm-provider"
EXCLUDED_URLS = "/health$,/health/upstream$,/admin/"


def tracer_provider_from_env() -> trace.TracerProvider:
    """OTLP 엔드포인트 환경 변수가 있으면 SDK TracerProvider, 없으면 전역(no-op) provider."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return trace.get_tracer_provider()
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    service_name = os.environ.get("OTEL_SERVICE_NAME", DEFAULT_SERVICE_NAME)
    provider = TracerProvider(resource=Resource.create({SERVICE_NAME: service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    return provider


def instrument_app(app: FastAPI, tracer_provider: trace.TracerProvider) -> None:
    """서버 span `{method} {route}`, 수신 traceparent를 부모로 사용."""
    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider, excluded_urls=EXCLUDED_URLS)


def instrument_client(client: httpx.AsyncClient, tracer_provider: trace.TracerProvider) -> None:
    """업스트림 호출 CLIENT span `{method}`, traceparent 헤더 주입."""
    HTTPXClientInstrumentor.instrument_client(client, tracer_provider=tracer_provider)
