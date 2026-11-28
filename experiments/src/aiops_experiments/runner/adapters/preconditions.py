"""사전 조건 메커니즘 구현 (docs/guides/experiments.md 사전 조건, evaluation/scenarios/README.md).

| 메커니즘 | 적용·복원 | 반영 확인 |
| `ssm.parameter` | SSM Parameter Store `GetParameter`(원래 값) → `PutParameter`(Overwrite) | 파라미터별 대상 지표 값 = 설정값 (`PARAMETER_EFFECTS`) |

- SSM 접근: AWS JSON 1.1 HTTP API를 httpx로 직접 호출(새 의존성 없음, R13). 대상 = 로컬 Floci(`127.0.0.1:4566`) 한정, 요청 서명 생략
- 대상 시스템 반영: 대상 서비스의 SSM 주기 조회 → 실행 중 설정 반영. 확인 = `/actuator/prometheus` 지표 (최대 30 s)
- 허용 파라미터: 반영 확인 지표가 정의된 이름만 (`PARAMETER_EFFECTS`). 값 범위 = 대상 서비스 허용 범위
- 변경 기록: 저장소에 변경 기록(`ChangeLogFile`)을 넘기면 `PutParameter` 성공마다 `changes.jsonl` 1줄 (적용·복원 공통)
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from aiops_experiments.artifact_files import metric_samples
from aiops_experiments.runner.adapters.injectors import CONNECTION_HOLD, MechanismUnavailableError
from aiops_experiments.runner.application.experiment import Precondition, PreconditionError
from aiops_experiments.runner.domain.scenario import Injection
from aiops_experiments.runner.domain.scenario import Precondition as PreconditionSpec

SSM_PARAMETER = "ssm.parameter"
SSM_PARAMS = frozenset({"name", "value"})
AWS_JSON_CONTENT_TYPE = "application/x-amz-json-1.1"
SSM_TARGET_PREFIX = "AmazonSSM."
DEFAULT_SSM_ENDPOINT = "http://127.0.0.1:4566"
VERIFY_TIMEOUT_SECONDS = 30.0
VERIFY_POLL_SECONDS = 1.0
DB_MAX_POOL_SIZE = "/aiops/target/usage-service/db-max-pool-size"


@dataclass(frozen=True)
class ParameterEffect:
    """파라미터 반영 확인: 서비스 지표 표본 전부 = 설정값. 값은 정수 범위 검사."""

    service: str
    metric: str
    minimum: int
    maximum: int


# usage-service: Hikari 최대 풀 크기 실행 중 반영, 허용 범위 1~50 (대상 시스템 검증 범위와 동일)
PARAMETER_EFFECTS: dict[str, ParameterEffect] = {
    DB_MAX_POOL_SIZE: ParameterEffect("usage-service", "hikaricp_connections_max", 1, 50),
}


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number


def check_preconditions(preconditions: Sequence[PreconditionSpec], injections: Sequence[Injection]) -> None:
    """실행 전 검사. 부하·적용 시작 전에 거부."""
    names: set[str] = set()
    for precondition in preconditions:
        if precondition.mechanism != SSM_PARAMETER:
            raise MechanismUnavailableError(
                f"unknown precondition mechanism {precondition.mechanism}; supported: ('{SSM_PARAMETER}',)"
            )
        if set(precondition.params) != SSM_PARAMS:
            raise MechanismUnavailableError(
                f"precondition {SSM_PARAMETER} requires params {{name, value}} only"
            )
        name = str(precondition.params["name"])
        effect = PARAMETER_EFFECTS.get(name)
        if effect is None:
            raise MechanismUnavailableError(
                f"SSM parameter {name} has no verification metric; supported: {tuple(PARAMETER_EFFECTS)}"
            )
        if name in names:
            raise MechanismUnavailableError(f"SSM parameter {name} set twice")
        names.add(name)
        value = _integer(precondition.params["value"])
        if value is None or not effect.minimum <= value <= effect.maximum:
            raise MechanismUnavailableError(
                f"SSM parameter {name} value must be an integer within {effect.minimum}..{effect.maximum}"
            )
        if name == DB_MAX_POOL_SIZE:
            for injection in injections:
                if injection.mechanism == CONNECTION_HOLD and int(injection.params["connections"]) > value:
                    raise MechanismUnavailableError(
                        f"{CONNECTION_HOLD} connections exceed pool size precondition ({value})"
                    )


class ChangeLog(Protocol):
    def record(
        self, name: str, previous_value: str | None, new_value: str, version: int | None, changed_at: datetime
    ) -> None: ...


@dataclass(frozen=True)
class ParameterChange:
    version: int
    changed_at: datetime


class SsmParameterStore:
    """SSM Parameter Store HTTP API (AWS JSON 1.1, `X-Amz-Target: AmazonSSM.<동작>`).

    change_log: `PutParameter` 성공마다 변경 1건 기록(이전 값 = 호출 측이 아는 값, 추가 조회 없음). None이면 미기록.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        change_log: ChangeLog | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._change_log = change_log
        self._now = now

    async def find_parameter(self, name: str) -> str | None:
        response = await self._call("GetParameter", {"Name": name})
        if response.status_code == 400 and str(response.json().get("__type", "")).endswith(
            "ParameterNotFound"
        ):
            return None
        self._raise_for_status("GetParameter", response)
        return str(response.json()["Parameter"]["Value"])

    async def put_parameter(self, name: str, value: str, previous_value: str | None = None) -> int:
        return (await self.change_parameter(name, value, previous_value)).version

    async def change_parameter(self, name: str, value: str, previous_value: str | None) -> ParameterChange:
        body = {"Name": name, "Value": value, "Type": "String", "Overwrite": True}
        response = await self._call("PutParameter", body)
        self._raise_for_status("PutParameter", response)
        change = ParameterChange(int(response.json().get("Version", 0)), self._now())
        if self._change_log is not None:
            self._change_log.record(name, previous_value, value, change.version, change.changed_at)
        return change

    async def _call(self, action: str, body: Mapping[str, Any]) -> httpx.Response:
        headers = {"X-Amz-Target": SSM_TARGET_PREFIX + action, "Content-Type": AWS_JSON_CONTENT_TYPE}
        try:
            return await self._client.post("/", json=dict(body), headers=headers)
        except httpx.HTTPError as exc:
            raise PreconditionError(f"SSM {action} request failed: {exc!r}") from exc

    @staticmethod
    def _raise_for_status(action: str, response: httpx.Response) -> None:
        if response.status_code != 200:
            raise PreconditionError(f"SSM {action} failed: {response.status_code} {response.text[:200]}")


class SsmParameterPrecondition:
    """SSM 파라미터 변경·복원. 반영 확인 = 대상 지표 값 일치(최대 `verify_timeout_seconds`)."""

    mechanism = SSM_PARAMETER

    def __init__(
        self,
        store: SsmParameterStore,
        metrics: httpx.AsyncClient,
        name: str,
        value: str,
        metrics_url: str,
        effect: ParameterEffect,
        verify_timeout_seconds: float = VERIFY_TIMEOUT_SECONDS,
        poll_seconds: float = VERIFY_POLL_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._metrics = metrics
        self._name = name
        self._value = value
        self._metrics_url = metrics_url
        self._effect = effect
        self._verify_timeout_seconds = verify_timeout_seconds
        self._poll_seconds = poll_seconds
        self._monotonic = monotonic
        self._original: str | None = None

    async def apply(self) -> Mapping[str, Any]:
        original = await self._store.find_parameter(self._name)
        if original is None:
            raise PreconditionError(f"SSM parameter {self._name} not found; original value unknown")
        self._original = original
        version = await self._store.put_parameter(self._name, self._value, previous_value=original)
        return {"name": self._name, "value": self._value, "original_value": original, "version": version}

    async def verify_applied(self) -> Mapping[str, Any]:
        return await self._await_metric(self._value)

    async def restore(self) -> Mapping[str, Any]:
        if self._original is None:  # 원래 값 조회 전 실패 → 변경 없음
            return {"name": self._name, "skipped": "not changed"}
        version = await self._store.put_parameter(self._name, self._original, previous_value=self._value)
        return {"name": self._name, "value": self._original, "version": version}

    async def verify_restored(self) -> Mapping[str, Any]:
        if self._original is None:
            return {"name": self._name, "skipped": "not changed"}
        return await self._await_metric(self._original)

    async def _await_metric(self, expected: str) -> Mapping[str, Any]:
        target = float(expected)
        started = self._monotonic()
        last: Any = None
        while True:
            try:
                response = await self._metrics.get(self._metrics_url)
                response.raise_for_status()
                values = [value for _, value in metric_samples(response.text, self._effect.metric)]
                last = values
                if values and all(value == target for value in values):
                    waited = round(self._monotonic() - started, 1)
                    return {"metric": self._effect.metric, "values": values, "waited_seconds": waited}
            except httpx.HTTPError as exc:
                last = repr(exc)
            if self._monotonic() - started >= self._verify_timeout_seconds:
                raise PreconditionError(
                    f"{self._effect.metric} not {expected} within {self._verify_timeout_seconds}s: last={last}"
                )
            await asyncio.sleep(self._poll_seconds)


def build_preconditions(
    preconditions: Sequence[PreconditionSpec],
    injections: Sequence[Injection],
    *,
    ssm: httpx.AsyncClient,
    metrics: httpx.AsyncClient,
    metrics_urls: Mapping[str, str],
    verify_timeout_seconds: float = VERIFY_TIMEOUT_SECONDS,
    poll_seconds: float = VERIFY_POLL_SECONDS,
    store: SsmParameterStore | None = None,
) -> list[Precondition]:
    """store: 변경 기록이 연결된 공용 저장소(설정 변경 주입과 공유). None이면 기록 없는 저장소."""
    check_preconditions(preconditions, injections)
    store = store or SsmParameterStore(ssm)
    built: list[Precondition] = []
    for precondition in preconditions:
        name = str(precondition.params["name"])
        effect = PARAMETER_EFFECTS[name]
        built.append(
            SsmParameterPrecondition(
                store,
                metrics,
                name,
                str(precondition.params["value"]),
                metrics_urls[effect.service],
                effect,
                verify_timeout_seconds,
                poll_seconds,
            )
        )
    return built
