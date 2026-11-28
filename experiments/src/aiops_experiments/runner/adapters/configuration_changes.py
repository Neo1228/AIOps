"""설정 변경 주입 `config.parameter`와 무관 변경(decoy) (docs/guides/experiments.md 설정 변경, target-system.md §7·§9).

| 구분 | 시나리오 | 적용 | 해제·복원 | 확인 |
| --- | --- | --- | --- | --- |
| 원인 변경 | `[[injections]]` | inject 단계 시작, 같은 단계의 관리 API 주입 뒤 | remove 단계: 원래 값 `PutParameter` | 파라미터 값. 적용·해제 후 `PROPAGATION_SECONDS` 경과 시 반영 지표(`PARAMETER_EFFECTS`)도 확인 |
| 무관 변경 | `[[decoys]]` | inject 시작 + 시드 결정 시각(`Scenario.decoy_offsets`) | 관측 수집 종료 후 원래 값 | 파라미터 값 |

- 원인 변경 대상: 실행 중 반영되는 파라미터(반영 확인 지표 정의)만. 무관 변경 대상: 기동 시 1회 조회 파라미터만
  (`STARTUP_ONLY_PARAMETERS`) → 실행 중 대상 동작 영향 없음
- 모든 변경은 공용 저장소(`SsmParameterStore`, 변경 기록 연결)로 수행 → `changes.jsonl`에 같은 형식으로 기록, 원인 구분 없음
- 대상 쪽 TTL 없음(SSM 값 자동 만료 미지원): 해제 = 실행기 `finally` 복원, 원래 값은 정답 파일 기록 (사전 조건과 같은 처리)
- 반영 지표 확인을 지연 확인으로 두는 이유: 단계 동작의 대기(최대 수 초)가 구간 경계 스냅숏 시각을 밀지 않도록 함
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import httpx

from aiops_experiments.artifact_files import metric_samples
from aiops_experiments.runner.adapters.injectors import (
    CONFIG_PARAMETER,
    CONNECTION_HOLD,
    MechanismUnavailableError,
)
from aiops_experiments.runner.adapters.preconditions import (
    PARAMETER_EFFECTS,
    ParameterEffect,
    SsmParameterStore,
)
from aiops_experiments.runner.application.experiment import (
    DecoyChange,
    InjectionError,
    Injector,
    PreconditionError,
)
from aiops_experiments.runner.domain.scenario import Decoy, Injection
from aiops_experiments.runner.domain.scenario import Precondition as PreconditionSpec

CONFIG_PARAMS = frozenset({"name", "value"})
# 반영 지연 상한: 조회 주기 5s + SSM 호출 상한 2s + 지표 갱신 1s (target-system.md §9) + 여유
PROPAGATION_SECONDS = 15.0
DURATION_VALUE = re.compile(r"^[1-9][0-9]*(ms|s|m)$")
# 기동 시 1회 조회 파라미터 (target-system.md §9): 실행 중 변경해도 대상 동작 불변 → 무관 변경 대상.
# usage-service reservation-ttl: 원인 변경과 같은 서비스의 무관 변경 (서비스 일치만으로 원인 구분 불가 조건)
STARTUP_ONLY_PARAMETERS = frozenset(
    {
        "/aiops/target/chat-api/agent-orchestrator-read-timeout",
        "/aiops/target/agent-orchestrator/agent-run-timeout",
        "/aiops/target/agent-orchestrator/usage-service-read-timeout",
        "/aiops/target/agent-orchestrator/llm-gateway-read-timeout",
        "/aiops/target/agent-orchestrator/tool-runtime-read-timeout",
        "/aiops/target/llm-gateway/llm-provider-read-timeout",
        "/aiops/target/usage-service/reservation-ttl",
    }
)


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


def _check_params(mechanism: str, params: Mapping[str, Any], role: str) -> str:
    if mechanism != CONFIG_PARAMETER:
        raise MechanismUnavailableError(
            f"unknown {role} mechanism {mechanism}; supported: ('{CONFIG_PARAMETER}',)"
        )
    if set(params) != CONFIG_PARAMS:
        raise MechanismUnavailableError(f"{role} {CONFIG_PARAMETER} requires params {{name, value}} only")
    return str(params["name"])


def check_configuration_changes(
    injections: Sequence[Injection], decoys: Sequence[Decoy], preconditions: Sequence[PreconditionSpec] = ()
) -> None:
    """실행 전 검사. 부하·적용 시작 전에 거부. 같은 파라미터의 중복 변경(사전 조건 포함) 거부."""
    names = {str(p.params.get("name")) for p in preconditions}
    causes = [injection for injection in injections if injection.mechanism == CONFIG_PARAMETER]
    if len(causes) > 1:
        raise MechanismUnavailableError(f"mechanism {CONFIG_PARAMETER} allows one injection per scenario")
    for cause in causes:
        name = _check_params(cause.mechanism, cause.params, "injection")
        effect = PARAMETER_EFFECTS.get(name)
        if effect is None:
            raise MechanismUnavailableError(
                f"SSM parameter {name} is not applied at runtime; supported: {tuple(PARAMETER_EFFECTS)}"
            )
        value = _integer(cause.params["value"])
        if value is None or not effect.minimum <= value <= effect.maximum:
            raise MechanismUnavailableError(
                f"SSM parameter {name} value must be an integer within {effect.minimum}..{effect.maximum}"
            )
        if name in names:
            raise MechanismUnavailableError(f"SSM parameter {name} set twice")
        names.add(name)
        for injection in injections:
            if injection.mechanism == CONNECTION_HOLD and int(injection.params["connections"]) > value:
                raise MechanismUnavailableError(
                    f"{CONNECTION_HOLD} connections exceed {CONFIG_PARAMETER} pool size ({value})"
                )
    for decoy in decoys:
        name = _check_params(decoy.mechanism, decoy.params, "decoy")
        if name not in STARTUP_ONLY_PARAMETERS:
            raise MechanismUnavailableError(
                f"decoy SSM parameter {name} may affect the running target; supported: "
                f"{tuple(sorted(STARTUP_ONLY_PARAMETERS))}"
            )
        if not DURATION_VALUE.match(str(decoy.params["value"])):
            raise MechanismUnavailableError(
                f"decoy SSM parameter {name} value must be a duration like 5s, 500ms or 6m"
            )
        if name in names:
            raise MechanismUnavailableError(f"SSM parameter {name} set twice")
        names.add(name)


class SsmParameterChangeInjector:
    """원인 변경: inject에서 변경, remove에서 원래 값 복원. 대상 TTL 없음 → 실행기 정리 경로가 복원 담당."""

    mechanism = CONFIG_PARAMETER

    def __init__(
        self,
        store: SsmParameterStore,
        metrics: httpx.AsyncClient,
        name: str,
        value: str,
        metrics_url: str,
        effect: ParameterEffect,
        propagation_seconds: float = PROPAGATION_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._metrics = metrics
        self._name = name
        self._value = value
        self._metrics_url = metrics_url
        self._effect = effect
        self._propagation_seconds = propagation_seconds
        self._monotonic = monotonic
        self._original: str | None = None
        self._changed_at = 0.0
        self._restored = False

    async def apply(self, ttl_seconds: int) -> Mapping[str, Any]:
        """ttl_seconds 미사용(SSM 자동 만료 없음). 반환값(정답 기록): 원래 값, SSM 버전, 변경 시각."""
        try:
            original = await self._store.find_parameter(self._name)
            if original is None:
                raise InjectionError(f"SSM parameter {self._name} not found; original value unknown")
            self._original = original
            change = await self._store.change_parameter(self._name, self._value, previous_value=original)
        except PreconditionError as exc:  # 저장소 오류 → 주입 오류(사전 조건 실패 종료 코드와 구분)
            raise InjectionError(str(exc)) from exc
        self._changed_at = self._monotonic()
        return {
            "name": self._name,
            "value": self._value,
            "original_value": original,
            "version": change.version,
            "changed_at": change.changed_at.isoformat(timespec="milliseconds"),
        }

    async def verify_active(self) -> Mapping[str, Any]:
        return await self._verify(self._value, InjectionError)

    async def remove(self) -> None:
        if self._original is None:  # 원래 값 조회 전 실패 → 변경 없음
            return
        try:
            await self._store.change_parameter(self._name, self._original, previous_value=self._value)
        except PreconditionError as exc:
            raise InjectionError(str(exc)) from exc
        self._changed_at = self._monotonic()
        self._restored = True

    async def verify_removed(self) -> Mapping[str, Any]:
        if self._original is None:
            return {"name": self._name, "skipped": "not changed"}
        if not self._restored:
            raise InjectionError(f"SSM parameter {self._name} not restored yet")
        return await self._verify(self._original, InjectionError)

    async def _verify(self, expected: str, error: type[Exception]) -> Mapping[str, Any]:
        try:
            stored = await self._store.find_parameter(self._name)
        except PreconditionError as exc:
            raise error(str(exc)) from exc
        if stored != expected:
            raise error(f"SSM parameter {self._name} is {stored!r}, expected {expected!r}")
        state: dict[str, Any] = {"name": self._name, "value": stored}
        if self._monotonic() - self._changed_at < self._propagation_seconds:
            state["metric"] = "pending"  # 반영 지연 구간: 지표 확인은 다음 확인 시점
            return state
        try:
            response = await self._metrics.get(self._metrics_url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise error(f"{self._effect.metric} read failed: {exc!r}") from exc
        values = [value for _, value in metric_samples(response.text, self._effect.metric)]
        if not values or any(value != float(expected) for value in values):
            raise error(f"{self._effect.metric} is {values}, expected {expected}")
        state["metric"] = {self._effect.metric: values}
        return state


class SsmParameterDecoyChange:
    """무관 변경: 예정 시각에 변경, 관측 수집 종료 후 원래 값 복원. 확인 = 저장 값 일치."""

    mechanism = CONFIG_PARAMETER

    def __init__(self, store: SsmParameterStore, name: str, value: str, offset_seconds: float) -> None:
        self._store = store
        self._name = name
        self._value = value
        self.offset_seconds = offset_seconds
        self._original: str | None = None

    async def apply(self) -> Mapping[str, Any]:
        try:
            original = await self._store.find_parameter(self._name)
            if original is None:
                raise InjectionError(f"SSM parameter {self._name} not found; original value unknown")
            self._original = original
            change = await self._store.change_parameter(self._name, self._value, previous_value=original)
        except PreconditionError as exc:  # 저장소 오류 → 실행 오류(사전 조건 실패 종료 코드와 구분)
            raise InjectionError(str(exc)) from exc
        return {
            "name": self._name,
            "value": self._value,
            "original_value": original,
            "version": change.version,
            "changed_at": change.changed_at.isoformat(timespec="milliseconds"),
        }

    async def verify_applied(self) -> Mapping[str, Any]:
        return await self._verify(self._value)

    async def restore(self) -> Mapping[str, Any]:
        if self._original is None:
            return {"name": self._name, "skipped": "not changed"}
        change = await self._store.change_parameter(self._name, self._original, previous_value=self._value)
        return {"name": self._name, "value": self._original, "version": change.version}

    async def verify_restored(self) -> Mapping[str, Any]:
        if self._original is None:
            return {"name": self._name, "skipped": "not changed"}
        return await self._verify(self._original)

    async def _verify(self, expected: str) -> Mapping[str, Any]:
        try:
            stored = await self._store.find_parameter(self._name)
        except PreconditionError as exc:
            raise InjectionError(str(exc)) from exc
        if stored != expected:
            raise InjectionError(f"SSM parameter {self._name} is {stored!r}, expected {expected!r}")
        return {"name": self._name, "value": stored}


def build_configuration_changes(
    injections: Sequence[Injection],
    decoys: Sequence[Decoy],
    *,
    store: SsmParameterStore,
    metrics: httpx.AsyncClient,
    metrics_urls: Mapping[str, str],
    offsets: Sequence[float] | None = None,
    preconditions: Sequence[PreconditionSpec] = (),
    propagation_seconds: float = PROPAGATION_SECONDS,
) -> tuple[list[Injector], list[DecoyChange]]:
    """(원인 변경 주입, 무관 변경). 원인 변경 주입은 관리 API 주입 목록 뒤에 붙여 inject 단계 마지막에 적용.

    offsets: 무관 변경별 실제 적용 시각(`Scenario.decoy_offsets()`). None이면 각 구간 하한.
    """
    check_configuration_changes(injections, decoys, preconditions)
    resolved = list(offsets) if offsets is not None else [d.offset_min_seconds for d in decoys]
    if len(resolved) != len(decoys):
        raise ValueError("offsets must match decoys")
    causes: list[Injector] = []
    for injection in injections:
        if injection.mechanism != CONFIG_PARAMETER:
            continue
        name = str(injection.params["name"])
        effect = PARAMETER_EFFECTS[name]
        causes.append(
            SsmParameterChangeInjector(
                store,
                metrics,
                name,
                str(injection.params["value"]),
                metrics_urls[effect.service],
                effect,
                propagation_seconds,
            )
        )
    built_decoys: list[DecoyChange] = [
        SsmParameterDecoyChange(store, str(d.params["name"]), str(d.params["value"]), offset)
        for d, offset in zip(decoys, resolved, strict=True)
    ]
    return causes, built_decoys
