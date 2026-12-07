"""JSON 한 줄 로그 (design-conventions §7.4). 필드 이름: Java 서비스 로그(Spring Boot `logstash` 형식)와 동일.

- 공통 필드: `@timestamp`(UTC ISO-8601), `@version`, `message`, `logger_name`, `thread_name`, `level`
  (`WARNING` → `WARN`), `level_value`(Logback 수치)
- trace 문맥: 현재 span이 유효하면 `trace_id`, `span_id`, `trace_flags` (Java agent MDC 필드와 동일 이름)
- 사건 필드: `logger.info(..., extra={KEY_VALUES: {...}})`의 키·값을 최상위 필드로 기록
  (SLF4J `addKeyValue` 대응)
- 예외: `stack_trace` (줄바꿈은 JSON 이스케이프 → 한 줄 유지)
- 접근 로그: uvicorn 평문 접근 로그 대신 `AccessLogMiddleware`가 요청 1건당 1줄 기록
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from starlette.types import ASGIApp, Message, Receive, Scope, Send

KEY_VALUES = "key_values"
ACCESS_LOGGER = "llm_provider.access"

# 헬스체크·장애 주입 Admin API 제외: trace 계측 제외 대상과 동일 (telemetry.EXCLUDED_URLS, 주입 흔적 방지)
EXCLUDED_PATHS = frozenset({"/health", "/health/upstream"})
EXCLUDED_PATH_PREFIX = "/admin/"
# 응답 시작 전 요청 취소(클라이언트 연결 종료 등) 기록 상태. nginx 관례 499 (Client Closed Request)
CLIENT_CLOSED_REQUEST = 499

# Logback 수준 이름·수치 (Java 로그와 같은 값)
_LEVELS = {
    logging.DEBUG: ("DEBUG", 10000),
    logging.INFO: ("INFO", 20000),
    logging.WARNING: ("WARN", 30000),
    logging.ERROR: ("ERROR", 40000),
    logging.CRITICAL: ("ERROR", 40000),
}

# 5xx 응답의 로그 수준·오류 코드. 기준: HTTP 상태 (llm-gateway의 제공자 실패 대응과 같은 코드 집합).
# 응답 본문 `error.code`는 미사용: 장애 주입 경로 이름(응답 유실 등)이 로그에 남지 않도록
_SERVER_ERRORS = {
    502: (logging.WARNING, "UPSTREAM_UNAVAILABLE"),
    503: (logging.WARNING, "UPSTREAM_UNAVAILABLE"),
    504: (logging.WARNING, "UPSTREAM_TIMEOUT"),
}
_OTHER_SERVER_ERROR = (logging.ERROR, "INTERNAL_ERROR")


class JsonLogFormatter(logging.Formatter):
    """로그 레코드 → JSON 한 줄."""

    def format(self, record: logging.LogRecord) -> str:
        level, level_value = _LEVELS.get(record.levelno, (record.levelname, record.levelno * 1000))
        document: dict[str, Any] = {
            "@timestamp": _timestamp(record.created),
            "@version": "1",
            "message": record.getMessage(),
            "logger_name": record.name,
            "thread_name": record.threadName,
            "level": level,
            "level_value": level_value,
        }
        span_context = trace.get_current_span().get_span_context()
        if span_context.is_valid:
            document["trace_id"] = format(span_context.trace_id, "032x")
            document["trace_flags"] = format(span_context.trace_flags, "02x")
            document["span_id"] = format(span_context.span_id, "016x")
        key_values = getattr(record, KEY_VALUES, None)
        if isinstance(key_values, dict):
            for key, value in key_values.items():
                document.setdefault(key, value)
        if record.exc_info:
            document["stack_trace"] = self.formatException(record.exc_info)
        elif record.stack_info:
            document["stack_trace"] = self.formatStack(record.stack_info)
        return json.dumps(document, ensure_ascii=False, separators=(",", ":"), default=str)


def _timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def log_config(level: str = "INFO") -> dict[str, Any]:
    """uvicorn `log_config`용 `dictConfig` 설정: 모든 로거 JSON 한 줄, uvicorn 평문 접근 로그 비활성."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": JsonLogFormatter}},
        "handlers": {
            "stdout": {"class": "logging.StreamHandler", "formatter": "json", "stream": "ext://sys.stdout"}
        },
        "root": {"handlers": ["stdout"], "level": level},
        "loggers": {
            # uvicorn 기본 설정의 자체 핸들러 제거 → root(JSON)로 전달
            "uvicorn": {"handlers": [], "level": level, "propagate": True},
            "uvicorn.error": {"handlers": [], "level": level, "propagate": True},
            # 평문 접근 로그 대신 AccessLogMiddleware 사용
            "uvicorn.access": {"handlers": [], "level": "WARNING", "propagate": False},
        },
    }


def access_log_level_and_error_code(status_code: int) -> tuple[int, str | None]:
    """응답 상태 → (로그 수준, 오류 코드). 5xx만 WARN·ERROR와 오류 코드, 나머지 INFO."""
    if status_code < 500:
        return logging.INFO, None
    return _SERVER_ERRORS.get(status_code, _OTHER_SERVER_ERROR)


class AccessLogMiddleware:
    """요청 1건당 JSON 접근 로그 1줄: method, path, status, duration_ms. 5xx는 WARN·ERROR와 `error_code`.

    처리 중 예외는 상태 500으로 기록 후 다시 전파 (예외 내용은 uvicorn 오류 로그가 기록).
    응답 시작 전 취소는 상태 499로 기록 후 다시 전파.
    순수 ASGI 미들웨어: 응답 유실 주입의 연결 종료 감지(`request.is_disconnected`) 동작 유지.
    """

    def __init__(self, app: ASGIApp, logger: logging.Logger | None = None) -> None:
        self.app = app
        self.logger = logger or logging.getLogger(ACCESS_LOGGER)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path in EXCLUDED_PATHS or path.startswith(EXCLUDED_PATH_PREFIX):
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_status(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        except asyncio.CancelledError:
            if not response_started:
                status_code = CLIENT_CLOSED_REQUEST
            raise
        except Exception:
            status_code = 500
            raise
        finally:
            provider = scope.get("state", {}).get("provider")
            self._log(scope["method"], path, status_code, (time.perf_counter() - started) * 1000, provider)

    def _log(
        self, method: str, path: str, status_code: int, duration_ms: float, provider: str | None = None
    ) -> None:
        level, error_code = access_log_level_and_error_code(status_code)
        key_values: dict[str, Any] = {
            "event": "http_request_completed",
            "http.request.method": method,
            "url.path": path,
            "http.response.status_code": status_code,
            "duration_ms": round(duration_ms),
        }
        if error_code is not None:
            key_values["error_code"] = error_code
        if provider:
            key_values["provider"] = provider
        self.logger.log(
            level,
            "%s %s %d %dms",
            method,
            path,
            status_code,
            round(duration_ms),
            extra={KEY_VALUES: key_values},
        )
