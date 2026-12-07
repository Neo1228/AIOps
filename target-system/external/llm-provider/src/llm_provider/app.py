"""외부 LLM 제공자 API 서버.

- 모델 API: OpenAI Chat Completions 호환 형태 (`POST /v1/chat/completions`)
  - 모델 별칭 → 실제 로컬 모델 매핑 후 업스트림(Ollama OpenAI 호환 API) 전달
  - 재현성: temperature·seed 기본값 주입, 요청값 우선
  - 응답 `model`: 별칭으로 복원(OpenAI 호환 형태 유지). 실제 업스트림 모델 이름: 응답 헤더 `X-Upstream-Model`
  - tools·tool_calls·usage: 그대로 전달
- Admin API: 장애 주입 (`GET/PUT/DELETE /admin/faults`). 로컬 실험 환경 전용
- 헬스: `/health` 프로세스 생존, `/health/upstream` 업스트림 확인
- 로그: JSON 한 줄, 요청 1건당 접근 로그 1줄 (`structured_logging`, 헬스·Admin API 제외)
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry.trace import TracerProvider
from pydantic import BaseModel, ConfigDict, Field

from llm_provider.faults import MAX_LATENCY_MS, MAX_TTL_SECONDS, FaultState
from llm_provider.settings import Settings
from llm_provider.structured_logging import AccessLogMiddleware
from llm_provider.telemetry import instrument_app, instrument_client, tracer_provider_from_env

DROP_POLL_SECONDS = 1.0
UPSTREAM_MODEL_HEADER = "X-Upstream-Model"
PROVIDER_HEADER = "X-Provider"


class ChatCompletionRequest(BaseModel):
    """검증 대상 최소 필드. 나머지 필드(tools, max_tokens 등)는 그대로 업스트림 전달."""

    model_config = ConfigDict(extra="allow")

    model: str = Field(min_length=1, max_length=128)
    messages: list[dict[str, Any]] = Field(min_length=1, max_length=256)
    stream: bool | None = None


class FaultRequest(BaseModel):
    latency_ms: int = Field(default=0, ge=0, le=MAX_LATENCY_MS)
    error_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    drop_response_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    ttl_seconds: int = Field(ge=1, le=MAX_TTL_SECONDS)


class FaultResponse(BaseModel):
    active: bool
    latency_ms: int = 0
    error_rate: float = 0.0
    drop_response_rate: float = 0.0
    remaining_seconds: float = 0.0


def openai_error(status_code: int, message: str, error_type: str, code: str, param: str | None = None):
    return JSONResponse(
        status_code=status_code,
        content={"error": {"message": message, "type": error_type, "param": param, "code": code}},
    )


def create_app(
    settings: Settings | None = None,
    faults: FaultState | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    transport: httpx.AsyncBaseTransport | None = None,
    tracer_provider: TracerProvider | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    faults = faults or FaultState(seed=settings.fault_seed)
    tracer_provider = tracer_provider or tracer_provider_from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        clients: dict[str, httpx.AsyncClient] = {}
        for name, provider in settings.providers.items():
            timeout = httpx.Timeout(provider.timeout_seconds, connect=min(5.0, provider.timeout_seconds))
            base_url = provider.base_url.rstrip("/") + "/"
            client = httpx.AsyncClient(
                base_url=base_url, timeout=timeout, headers=provider.headers(), transport=transport
            )
            instrument_client(client, tracer_provider)
            clients[name] = client
        app.state.upstreams = clients
        try:
            yield
        finally:
            for client in clients.values():
                await client.aclose()

    app = FastAPI(title="llm-provider", lifespan=lifespan)
    # 접근 로그: 서버 span 안쪽에서 기록 (trace_id·span_id 포함)
    app.add_middleware(AccessLogMiddleware)
    instrument_app(app, tracer_provider)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if not request.url.path.startswith("/v1/"):
            return await request_validation_exception_handler(request, exc)
        first = exc.errors()[0] if exc.errors() else {}
        location = [str(part) for part in first.get("loc", ()) if part != "body"]
        return openai_error(
            400,
            str(first.get("msg", "invalid request")),
            "invalid_request_error",
            "invalid_request",
            ".".join(location) or None,
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "UP"}

    @app.get("/health/upstream")
    async def upstream_health(request: Request):
        clients: dict[str, httpx.AsyncClient] = request.app.state.upstreams
        missing: list[str] = []
        multi = len(settings.providers) > 1
        for name, provider in settings.providers.items():
            try:
                response = await clients[name].get("models")
                response.raise_for_status()
                available = {item.get("id") for item in response.json().get("data", [])}
            except (httpx.HTTPError, ValueError, AttributeError) as exc:
                return JSONResponse(
                    status_code=503,
                    content={"status": "DOWN", "detail": f"{name}:{type(exc).__name__}"},
                )
            missing.extend(
                f"{name}:{model}" if multi else model
                for model in sorted(set(provider.model_map.values()) - available)
            )
        status = "UP" if not missing else "DOWN"
        return JSONResponse(
            status_code=200 if not missing else 503,
            content={
                "status": status,
                "missing_models": missing,
                "default_provider": settings.default_provider,
                "fallbacks": list(settings.fallbacks),
            },
        )

    @app.get("/v1/models")
    async def list_models() -> dict:
        return {
            "object": "list",
            "data": [
                {"id": alias, "object": "model", "owned_by": "aiops-target"} for alias in settings.aliases
            ],
        }

    @app.post("/v1/chat/completions")
    async def create_chat_completion(body: ChatCompletionRequest, request: Request):
        fault = faults.current()
        if fault is not None:
            if fault.latency_ms:
                await sleep(fault.latency_ms / 1000)
            if faults.should_fail(fault):
                return openai_error(
                    503, "provider temporarily unavailable", "server_error", "service_unavailable"
                )

        alias = body.model
        candidates = settings.candidates(alias)
        if not candidates:
            return openai_error(
                404,
                f"The model '{alias}' does not exist",
                "invalid_request_error",
                "model_not_found",
                "model",
            )
        if body.stream:
            return openai_error(
                400, "stream is not supported", "invalid_request_error", "invalid_request", "stream"
            )

        original: dict[str, Any] = dict(await request.json())
        last_failure: str | None = None
        upstream = None
        _, upstream_model = candidates[0]
        for attempt, (candidate_provider, candidate_model) in enumerate(candidates):
            payload = dict(original)
            payload["model"] = candidate_model
            if payload.get("temperature") is None:
                payload["temperature"] = settings.default_temperature
            if payload.get("seed") is None:
                payload["seed"] = settings.default_seed
            client = request.app.state.upstreams[candidate_provider.name]
            try:
                upstream = await client.post("chat/completions", json=payload)
            except httpx.TimeoutException:
                last_failure = "upstream_timeout"
                continue
            except httpx.TransportError:
                last_failure = "upstream_unavailable"
                continue
            if upstream.status_code >= 500 and attempt + 1 < len(candidates):
                last_failure = "upstream_error"
                continue
            provider = candidate_provider
            upstream_model = candidate_model
            request.state.provider = provider.name
            break
        if upstream is None:
            if last_failure == "upstream_timeout":
                return openai_error(504, "upstream request timed out", "server_error", last_failure)
            return openai_error(
                502, "upstream connection failed", "server_error", last_failure or "upstream_unavailable"
            )

        try:
            content = upstream.json()
        except json.JSONDecodeError:
            return openai_error(
                502, "upstream returned invalid response", "server_error", "upstream_invalid_response"
            )

        headers: dict[str, str] = {"X-Provider": provider.name}
        if upstream.is_success and isinstance(content, dict):
            reported = content.get("model")
            # 업스트림 응답의 모델 이름 우선, 부재·비문자열이면 매핑 대상 모델 이름
            headers[UPSTREAM_MODEL_HEADER] = (
                reported if isinstance(reported, str) and reported else upstream_model
            )
            content["model"] = alias

        # 응답 유실: 업스트림 호출(토큰 소비)은 실제 수행, 응답은 미반환.
        # 연결 강제 종료 대신 hold 선택 근거: ASGI 서버가 미응답 종료를 500으로 바꿔 보내므로
        # "결과 미확인" 재현 불가. hold는 호출자 read timeout 경과까지 무응답 → OUTCOME_UNKNOWN 재현
        if fault is not None and faults.should_drop_response(fault):
            await _hold_until_disconnected(request, settings.drop_hold_seconds, sleep)
            return openai_error(504, "response dropped", "server_error", "response_dropped")

        return JSONResponse(status_code=upstream.status_code, content=content, headers=headers)

    @app.get("/admin/faults", response_model=FaultResponse)
    async def get_fault() -> FaultResponse:
        fault = faults.current()
        if fault is None:
            return FaultResponse(active=False)
        return FaultResponse(
            active=True,
            latency_ms=fault.latency_ms,
            error_rate=fault.error_rate,
            drop_response_rate=fault.drop_response_rate,
            remaining_seconds=faults.remaining_seconds(fault),
        )

    @app.put("/admin/faults", response_model=FaultResponse)
    async def set_fault(request: FaultRequest) -> FaultResponse:
        try:
            faults.set(
                request.latency_ms, request.error_rate, request.ttl_seconds, request.drop_response_rate
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await get_fault()

    @app.delete("/admin/faults", status_code=204)
    async def clear_fault() -> Response:
        faults.clear()
        return Response(status_code=204)

    return app


async def _hold_until_disconnected(
    request: Request, hold_seconds: int, sleep: Callable[[float], Awaitable[None]]
) -> None:
    waited = 0.0
    while waited < hold_seconds:
        if await request.is_disconnected():
            return
        await sleep(DROP_POLL_SECONDS)
        waited += DROP_POLL_SECONDS


app = create_app()
