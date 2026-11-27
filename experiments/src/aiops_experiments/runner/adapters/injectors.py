"""주입 메커니즘 구현 (docs/architecture/target-system.md §7).

| 메커니즘 | 구현 |
| `provider.latency`, `provider.error-rate`, `provider.response-drop` | llm-provider `PUT/GET/DELETE /admin/faults` |
| `request.invalid-payload` | 부하 생성기 무효 입력 비율 변경 (프로세스 내부, 실행 종료와 함께 소멸) |

llm-provider 주입 상태는 1개 → 같은 시나리오의 provider.* 메커니즘은 PUT 1회로 병합.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.application.experiment import InjectionError, Injector
from aiops_experiments.runner.domain.scenario import Injection

PROVIDER_FIELDS = {
    "provider.latency": "latency_ms",
    "provider.error-rate": "error_rate",
    "provider.response-drop": "drop_response_rate",
}
INVALID_PAYLOAD = "request.invalid-payload"
UNAVAILABLE_MECHANISMS = {
    "db.connection-hold": "구현 방식 미결정 (ROADMAP P0-15)",
    "config.parameter": "실행기 미구현 (Phase 0 범위 밖)",
    "deploy.version": "실행기 미구현 (Phase 0 범위 밖)",
}
SUPPORTED_MECHANISMS = (*PROVIDER_FIELDS, INVALID_PAYLOAD)


class MechanismUnavailableError(ValueError):
    pass


def check_mechanisms(injections: Sequence[Injection]) -> None:
    """실행 전 검사. 부하·주입 시작 전에 거부."""
    for injection in injections:
        mechanism = injection.mechanism
        if mechanism in UNAVAILABLE_MECHANISMS:
            raise MechanismUnavailableError(
                f"mechanism {mechanism} not available: {UNAVAILABLE_MECHANISMS[mechanism]}"
            )
        if mechanism not in SUPPORTED_MECHANISMS:
            raise MechanismUnavailableError(
                f"unknown mechanism {mechanism}; supported: {SUPPORTED_MECHANISMS}"
            )
        required = PROVIDER_FIELDS.get(mechanism, "ratio")
        if set(injection.params) != {required}:
            raise MechanismUnavailableError(f"mechanism {mechanism} requires params {{{required}}} only")


def build_injectors(
    injections: Sequence[Injection], provider_admin: httpx.AsyncClient, mix: MessageMix
) -> list[Injector]:
    check_mechanisms(injections)
    injectors: list[Injector] = []
    provider_fields = {
        PROVIDER_FIELDS[i.mechanism]: i.params[PROVIDER_FIELDS[i.mechanism]]
        for i in injections
        if i.mechanism in PROVIDER_FIELDS
    }
    if provider_fields:
        mechanisms = "+".join(i.mechanism for i in injections if i.mechanism in PROVIDER_FIELDS)
        injectors.append(LlmProviderFaultInjector(provider_admin, provider_fields, mechanisms))
    for injection in injections:
        if injection.mechanism == INVALID_PAYLOAD:
            injectors.append(InvalidPayloadInjector(mix, float(injection.params["ratio"])))
    return injectors


class LlmProviderFaultInjector:
    """llm-provider 장애 주입 Admin API. 모든 PUT에 TTL 지정 (AGENTS.md R6)."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        fields: Mapping[str, float | int],
        mechanism: str,
        verify_attempts: int = 3,
        verify_retry_seconds: float = 0.5,
    ) -> None:
        self.mechanism = mechanism
        self._client = client
        self._fields = dict(fields)
        self._verify_attempts = verify_attempts
        self._verify_retry_seconds = verify_retry_seconds

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]:
        response = await self._client.put("/admin/faults", json={**self._fields, "ttl_seconds": ttl_seconds})
        if response.status_code != 200:
            raise InjectionError(f"PUT /admin/faults failed: {response.status_code} {response.text[:200]}")
        return response.json()

    async def verify_active(self) -> Mapping[str, Any]:
        state = await self._state()
        if not state.get("active") or any(state.get(k) != v for k, v in self._fields.items()):
            raise InjectionError(f"injection not active as requested: {state}")
        return state

    async def remove(self) -> None:
        response = await self._client.delete("/admin/faults")
        if response.status_code != 204:
            raise InjectionError(f"DELETE /admin/faults failed: {response.status_code}")

    async def verify_removed(self) -> Mapping[str, Any]:
        state: Mapping[str, Any] = {}
        for attempt in range(self._verify_attempts):
            state = await self._state()
            if state.get("active") is False:
                return state
            if attempt + 1 < self._verify_attempts:
                await asyncio.sleep(self._verify_retry_seconds)
        raise InjectionError(f"injection still active after DELETE: {state}")

    async def _state(self) -> Mapping[str, Any]:
        response = await self._client.get("/admin/faults")
        if response.status_code != 200:
            raise InjectionError(f"GET /admin/faults failed: {response.status_code}")
        return response.json()


class InvalidPayloadInjector:
    """부하 생성기의 무효 입력 비율 변경. 해제 시 주입 전 비율 복원."""

    mechanism = INVALID_PAYLOAD

    def __init__(self, mix: MessageMix, ratio: float) -> None:
        self._mix = mix
        self._ratio = ratio
        self._baseline_ratio = mix.invalid_ratio

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]:
        self._mix.invalid_ratio = self._ratio
        return {"invalid_ratio": self._ratio}

    async def verify_active(self) -> Mapping[str, Any]:
        if self._mix.invalid_ratio != self._ratio:
            raise InjectionError(f"invalid_ratio is {self._mix.invalid_ratio}, expected {self._ratio}")
        return {"invalid_ratio": self._mix.invalid_ratio}

    async def remove(self) -> None:
        self._mix.invalid_ratio = self._baseline_ratio

    async def verify_removed(self) -> Mapping[str, Any]:
        if self._mix.invalid_ratio != self._baseline_ratio:
            raise InjectionError(
                f"invalid_ratio is {self._mix.invalid_ratio}, expected {self._baseline_ratio}"
            )
        return {"invalid_ratio": self._mix.invalid_ratio}
