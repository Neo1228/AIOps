"""MCP 카탈로그 접근 제어: bearer token, 분당 요청 제한, 감사 로그."""

from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("mcp_catalog.audit")


@dataclass(frozen=True)
class SecuritySettings:
    token: str = ""
    requests_per_minute: int = 120


class RateLimiter:
    """프로세스 메모리 고정 창 제한. 다중 인스턴스 공유는 범위 밖."""

    def __init__(self, requests_per_minute: int) -> None:
        self.requests_per_minute = max(1, requests_per_minute)
        self._windows: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        window = self._windows.setdefault(key, deque())
        while window and now - window[0] >= 60.0:
            window.popleft()
        if len(window) >= self.requests_per_minute:
            return False
        window.append(now)
        return True


def check_request(request: Request, settings: SecuritySettings, limiter: RateLimiter) -> JSONResponse | None:
    """인증·제한 위반 응답. 통과 시 None."""
    client = request.client.host if request.client else "unknown"
    if settings.token:
        expected = f"Bearer {settings.token}"
        if request.headers.get("authorization") != expected:
            _audit("unauthorized", client, request.url.path)
            return _error(401, "unauthorized")
    if not limiter.allow(f"{settings.token}:{client}"):
        _audit("rate_limited", client, request.url.path)
        return _error(429, "too many requests")
    return None


def _audit(result: str, client: str, path: str) -> None:
    logger.info(
        json.dumps(
            {"event": "mcp_request", "result": result, "client": client, "path": path},
            ensure_ascii=False,
        )
    )


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": message}},
        status_code=status,
    )
