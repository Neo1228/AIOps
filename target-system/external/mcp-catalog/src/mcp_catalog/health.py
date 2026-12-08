"""서비스 상태 조회. Compose DNS 이름을 기본값으로 두고 환경 변수로 덮어쓴다."""

from __future__ import annotations

import os
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

import httpx
from prometheus_client import Counter, Histogram

DEFAULT_TARGETS = {
    "chat-api": "http://chat-api:8080",
    "agent-orchestrator": "http://agent-orchestrator:8081",
    "llm-gateway": "http://llm-gateway:8082",
    "usage-service": "http://usage-service:8083",
    "tool-runtime": "http://tool-runtime:8084",
}


PROBE_COUNT = Counter("mcp_catalog_probe_total", "서비스 health probe 결과", ["status"])
PROBE_DURATION = Histogram("mcp_catalog_probe_duration_seconds", "서비스 health probe 지연")


class StatusProbe:
    """Actuator health를 조회하고 짧게 캐시한다. 외부 호출 실패는 UNREACHABLE로 반환."""

    def __init__(
        self,
        targets: dict[str, str] | None = None,
        timeout_seconds: float = 1.0,
        cache_seconds: float = 2.0,
        transport: httpx.AsyncBaseTransport | None = None,
        history_size: int = 60,
    ) -> None:
        self.targets = dict(targets or DEFAULT_TARGETS)
        self.cache_seconds = max(0.0, cache_seconds)
        self._client = httpx.AsyncClient(timeout=timeout_seconds, transport=transport)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._history: dict[str, deque[dict[str, Any]]] = {
            service: deque(maxlen=max(1, history_size)) for service in self.targets
        }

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
        history = int(os.getenv("CATALOG_HISTORY_SIZE", "60"))
        return cls(targets=targets, timeout_seconds=timeout, cache_seconds=cache, history_size=history)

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
        started = time.monotonic()
        try:
            response = await self._client.get(target.rstrip("/") + "/actuator/health")
            status = _status_of(response)
        except httpx.HTTPError:
            status = "UNREACHABLE"
        PROBE_COUNT.labels(status).inc()
        PROBE_DURATION.observe(time.monotonic() - started)
        checked_at = _now()
        self._history[service].append({"status": status, "checked_at": checked_at})
        return {"service": service, "status": status, "source": "live", "checked_at": checked_at}

    async def history(self, service: str, limit: int = 10) -> dict[str, Any]:
        target = self.targets.get(service)
        if target is None:
            return {
                "service": service,
                "status": "UNKNOWN",
                "samples": [],
                "samples_total": 0,
                "uptime": 0.0,
                "last_status": "UNKNOWN",
            }
        samples = list(self._history.get(service, ()))[-max(1, min(limit, 20)) :]
        total = len(self._history.get(service, ()))
        up = sum(1 for sample in self._history.get(service, ()) if sample["status"] == "UP")
        return {
            "service": service,
            "status": samples[-1]["status"] if samples else "UNKNOWN",
            "samples": samples,
            "samples_total": total,
            "uptime": round(up / total, 3) if total else 0.0,
            "last_status": samples[-1]["status"] if samples else "UNKNOWN",
        }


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
