"""서비스 상태 조회. Compose DNS 이름을 기본값으로 두고 환경 변수로 덮어쓴다."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from typing import Any

import httpx

DEFAULT_TARGETS = {
    "chat-api": "http://chat-api:8080",
    "agent-orchestrator": "http://agent-orchestrator:8081",
    "llm-gateway": "http://llm-gateway:8082",
    "usage-service": "http://usage-service:8083",
    "tool-runtime": "http://tool-runtime:8084",
}


class StatusProbe:
    """Actuator health를 조회하고 짧게 캐시한다. 외부 호출 실패는 UNREACHABLE로 반환."""

    def __init__(
        self,
        targets: dict[str, str] | None = None,
        timeout_seconds: float = 1.0,
        cache_seconds: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.targets = dict(targets or DEFAULT_TARGETS)
        self.cache_seconds = max(0.0, cache_seconds)
        self._client = httpx.AsyncClient(timeout=timeout_seconds, transport=transport)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @classmethod
    def from_env(cls) -> StatusProbe:
        raw = os.getenv("CATALOG_SERVICE_URLS", "").strip()
        targets = dict(DEFAULT_TARGETS)
        if raw:
            for entry in raw.split(","):
                name, separator, url = entry.partition("=")
                if separator and name.strip() and url.strip():
                    targets[name.strip()] = url.strip()
        timeout = float(os.getenv("CATALOG_HEALTH_TIMEOUT_SECONDS", "1.0"))
        cache = float(os.getenv("CATALOG_HEALTH_CACHE_SECONDS", "2.0"))
        return cls(targets=targets, timeout_seconds=timeout, cache_seconds=cache)

    async def status(self, service: str) -> dict[str, Any]:
        target = self.targets.get(service)
        if target is None:
            return {
                "service": service,
                "status": "UNKNOWN",
                "source": "catalog",
                "checked_at": _now(),
            }
        now = time.monotonic()
        cached = self._cache.get(service)
        if cached is not None and now - cached[0] < self.cache_seconds:
            return cached[1]
        result = await self._probe(service, target)
        self._cache[service] = (now, result)
        return result

    async def _probe(self, service: str, target: str) -> dict[str, Any]:
        try:
            response = await self._client.get(target.rstrip("/") + "/actuator/health")
            status = _status_of(response)
        except httpx.HTTPError:
            status = "UNREACHABLE"
        return {"service": service, "status": status, "source": "live", "checked_at": _now()}


def _status_of(response: httpx.Response) -> str:
    if response.status_code >= 500:
        return "DOWN"
    if response.status_code >= 400:
        return "DEGRADED"
    try:
        body = response.json()
    except ValueError:
        return "UP"
    if isinstance(body, dict) and isinstance(body.get("status"), str):
        return body["status"]
    return "UP"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
