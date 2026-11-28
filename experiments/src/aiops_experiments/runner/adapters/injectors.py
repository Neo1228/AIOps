"""주입 메커니즘 구현 (docs/architecture/target-system.md §7).

| 메커니즘 | 구현 |
| `provider.latency`, `provider.error-rate`, `provider.response-drop` | llm-provider `PUT/GET/DELETE /admin/faults` |
| `db.connection-hold` | usage-service `PUT/GET/DELETE /admin/faults/db-connection-hold` (ADR-0012) |
| `request.invalid-payload` | 부하 생성기 무효 입력 비율 변경 (프로세스 내부, 실행 종료와 함께 소멸) |
| `request.low-quota-workspace` | 부하 생성기의 소량 한도 워크스페이스 송신 비율 변경 (같은 방식, target 상태 불변) |
| `config.parameter` | SSM 파라미터 변경 (`configuration_changes.py`, 이 모듈은 이름만 허용·생성 제외) |

llm-provider 주입 상태는 1개 → 같은 시나리오의 provider.* 메커니즘은 PUT 1회로 병합.
관리 API 주입은 공통 규칙: 모든 PUT에 TTL 지정, 해제 = DELETE 후 GET `active: false` 확인 (AGENTS.md R6).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from aiops_experiments.loadgen.domain.workload import MessageMix
from aiops_experiments.runner.application.experiment import InjectionError, Injector
from aiops_experiments.runner.domain.scenario import Injection

PROVIDER_FAULT_PATH = "/admin/faults"
CONNECTION_HOLD_PATH = "/admin/faults/db-connection-hold"
PROVIDER_FIELDS = {
    "provider.latency": "latency_ms",
    "provider.error-rate": "error_rate",
    "provider.response-drop": "drop_response_rate",
}
CONNECTION_HOLD = "db.connection-hold"
INVALID_PAYLOAD = "request.invalid-payload"
LOW_QUOTA_WORKSPACE = "request.low-quota-workspace"
RATIO_MECHANISMS = (INVALID_PAYLOAD, LOW_QUOTA_WORKSPACE)
MECHANISM_PARAMS = {
    **PROVIDER_FIELDS,
    CONNECTION_HOLD: "connections",
    INVALID_PAYLOAD: "ratio",
    LOW_QUOTA_WORKSPACE: "ratio",
}
UNAVAILABLE_MECHANISMS = {
    "deploy.version": "실행기 미구현 (Phase 0 범위 밖)",
}
# 별도 모듈 구현 메커니즘: 파라미터 검사·생성은 configuration_changes 모듈
CONFIG_PARAMETER = "config.parameter"
SUPPORTED_MECHANISMS = (*MECHANISM_PARAMS, CONFIG_PARAMETER)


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
        if mechanism == CONFIG_PARAMETER:
            continue
        if mechanism not in SUPPORTED_MECHANISMS:
            raise MechanismUnavailableError(
                f"unknown mechanism {mechanism}; supported: {SUPPORTED_MECHANISMS}"
            )
        required = MECHANISM_PARAMS[mechanism]
        if set(injection.params) != {required}:
            raise MechanismUnavailableError(f"mechanism {mechanism} requires params {{{required}}} only")
        if mechanism == CONNECTION_HOLD:
            connections = injection.params[required]
            if isinstance(connections, bool) or not isinstance(connections, int) or connections < 1:
                raise MechanismUnavailableError(f"mechanism {mechanism} requires integer connections >= 1")
        if mechanism in RATIO_MECHANISMS:
            ratio = injection.params[required]
            if isinstance(ratio, bool) or not 0.0 <= float(ratio) <= 1.0:
                raise MechanismUnavailableError(f"mechanism {mechanism} requires ratio within 0.0..1.0")
    for mechanism in (CONNECTION_HOLD, *RATIO_MECHANISMS):
        if sum(i.mechanism == mechanism for i in injections) > 1:
            raise MechanismUnavailableError(f"mechanism {mechanism} allows one injection per scenario")


def uses_low_quota_workspace(injections: Sequence[Injection]) -> bool:
    """소량 한도 워크스페이스 대화 준비 필요 여부 (부하 생성기 준비 단계)."""
    return any(i.mechanism == LOW_QUOTA_WORKSPACE for i in injections)


def build_injectors(
    injections: Sequence[Injection],
    mix: MessageMix,
    *,
    provider_admin: httpx.AsyncClient,
    usage_admin: httpx.AsyncClient,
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
        injectors.append(AdminFaultInjector(provider_admin, PROVIDER_FAULT_PATH, provider_fields, mechanisms))
    for injection in injections:
        if injection.mechanism == CONNECTION_HOLD:
            fields = {"connections": int(injection.params["connections"])}
            injectors.append(AdminFaultInjector(usage_admin, CONNECTION_HOLD_PATH, fields, CONNECTION_HOLD))
        elif injection.mechanism == INVALID_PAYLOAD:
            injectors.append(InvalidPayloadInjector(mix, float(injection.params["ratio"])))
        elif injection.mechanism == LOW_QUOTA_WORKSPACE:
            injectors.append(LowQuotaWorkspaceInjector(mix, float(injection.params["ratio"])))
    return injectors


class AdminFaultInjector:
    """대상 시스템 장애 주입 관리 API (`PUT/GET/DELETE <path>`). 모든 PUT에 TTL 지정 (AGENTS.md R6).

    응답 형식: `active`(bool) + 주입 필드. 주입 확인 = `active` 참·요청 필드 일치, 해제 확인 = `active` 거짓.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        path: str,
        fields: Mapping[str, float | int],
        mechanism: str,
        verify_attempts: int = 3,
        verify_retry_seconds: float = 0.5,
    ) -> None:
        self.mechanism = mechanism
        self._client = client
        self._path = path
        self._fields = dict(fields)
        self._verify_attempts = verify_attempts
        self._verify_retry_seconds = verify_retry_seconds

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]:
        response = await self._client.put(self._path, json={**self._fields, "ttl_seconds": ttl_seconds})
        if response.status_code != 200:
            raise InjectionError(f"PUT {self._path} failed: {response.status_code} {response.text[:200]}")
        return response.json()

    async def verify_active(self) -> Mapping[str, Any]:
        state = await self._state()
        if not state.get("active") or any(state.get(k) != v for k, v in self._fields.items()):
            raise InjectionError(f"injection not active as requested: {state}")
        return state

    async def remove(self) -> None:
        response = await self._client.delete(self._path)
        if response.status_code != 204:
            raise InjectionError(f"DELETE {self._path} failed: {response.status_code}")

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
        response = await self._client.get(self._path)
        if response.status_code != 200:
            raise InjectionError(f"GET {self._path} failed: {response.status_code}")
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


class LowQuotaWorkspaceInjector:
    """부하 생성기의 소량 한도 워크스페이스 송신 비율 변경. 해제 시 주입 전 비율 복원.

    대상 시스템 상태 변경 없음: 쿼터 예약 거절(429)은 사용량 미변경, 실행기 종료와 함께 소멸.
    """

    mechanism = LOW_QUOTA_WORKSPACE

    def __init__(self, mix: MessageMix, ratio: float) -> None:
        self._mix = mix
        self._ratio = ratio
        self._baseline_ratio = mix.low_quota_ratio

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]:
        try:
            self._mix.low_quota_ratio = self._ratio
        except ValueError as exc:
            raise InjectionError(str(exc)) from exc
        return {"low_quota_ratio": self._ratio}

    async def verify_active(self) -> Mapping[str, Any]:
        if self._mix.low_quota_ratio != self._ratio:
            raise InjectionError(f"low_quota_ratio is {self._mix.low_quota_ratio}, expected {self._ratio}")
        return {"low_quota_ratio": self._mix.low_quota_ratio}

    async def remove(self) -> None:
        self._mix.low_quota_ratio = self._baseline_ratio

    async def verify_removed(self) -> Mapping[str, Any]:
        if self._mix.low_quota_ratio != self._baseline_ratio:
            raise InjectionError(
                f"low_quota_ratio is {self._mix.low_quota_ratio}, expected {self._baseline_ratio}"
            )
        return {"low_quota_ratio": self._mix.low_quota_ratio}
