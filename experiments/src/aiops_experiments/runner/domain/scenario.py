"""시나리오 정의 (evaluation/scenarios/*.toml의 도메인 표현).

단계 순서 고정: baseline → inject → hold → remove → recover (docs/guides/experiments.md).
사전 조건(precondition): baseline 전 적용, 실행 종료 후 복원하는 대상 설정 (예: SSM 파라미터).
관측 구간은 단계와 무관한 고정 길이(`load.window_seconds`). 단계↔구간 대응은 정답 파일 한정 기록 (AGENTS.md R4).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from aiops_experiments.loadgen.domain.schedule import LoadSchedule

MAX_INJECTION_TTL_SECONDS = 1800  # llm-provider MAX_TTL_SECONDS, usage-service DbConnectionHold.MAX_TTL
DEFAULT_TTL_MARGIN_SECONDS = 30
DEFAULT_WINDOW_SECONDS = 10.0
SCENARIO_ID_PATTERN = re.compile(r"^S\d{2}$")
_EPSILON = 1e-9


class ScenarioError(ValueError):
    pass


class PhaseName(StrEnum):
    BASELINE = "baseline"
    INJECT = "inject"
    HOLD = "hold"
    REMOVE = "remove"
    RECOVER = "recover"


@dataclass(frozen=True)
class Phase:
    name: PhaseName
    duration_seconds: float

    def __post_init__(self) -> None:
        if self.duration_seconds <= 0:
            raise ScenarioError(f"phase {self.name}: duration must be > 0")


@dataclass(frozen=True)
class Injection:
    mechanism: str
    params: Mapping[str, float | int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.mechanism:
            raise ScenarioError("injection mechanism required")
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))


@dataclass(frozen=True)
class Precondition:
    """baseline 전 대상 설정 변경, 실행 종료 후 원래 값 복원. 장애 주입 아님: 평가 조건(분리 키)의 일부."""

    mechanism: str
    params: Mapping[str, str | float | int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.mechanism:
            raise ScenarioError("precondition mechanism required")
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))


@dataclass(frozen=True)
class LoadProfile:
    rps: float
    seed: int
    invalid_ratio: float = 0.0
    window_seconds: float = DEFAULT_WINDOW_SECONDS

    def __post_init__(self) -> None:
        if self.rps <= 0:
            raise ScenarioError("load.rps must be > 0")
        if not 0.0 <= self.invalid_ratio <= 1.0:
            raise ScenarioError("load.invalid_ratio must be within 0.0..1.0")
        if self.window_seconds <= 0:
            raise ScenarioError("load.window_seconds must be > 0")


@dataclass(frozen=True)
class ExpectedRootCause:
    service: str
    description: str


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    title: str
    phases: tuple[Phase, ...]
    injections: tuple[Injection, ...]
    load: LoadProfile
    expected_root_cause: ExpectedRootCause
    ttl_margin_seconds: int = DEFAULT_TTL_MARGIN_SECONDS
    preconditions: tuple[Precondition, ...] = ()

    def __post_init__(self) -> None:
        if not SCENARIO_ID_PATTERN.match(self.scenario_id):
            raise ScenarioError(f"scenario id must match S00..S99: {self.scenario_id}")
        if tuple(phase.name for phase in self.phases) != tuple(PhaseName):
            raise ScenarioError(f"phases must be exactly {[name.value for name in PhaseName]} in order")
        if not self.injections:
            raise ScenarioError("at least one injection required")
        if self.ttl_margin_seconds < 0:
            raise ScenarioError("ttl_margin_seconds must be >= 0")
        if self.injection_ttl_seconds() > MAX_INJECTION_TTL_SECONDS:
            raise ScenarioError(
                f"injection TTL exceeds {MAX_INJECTION_TTL_SECONDS}s: shorten inject/hold phases"
            )

    def phase(self, name: PhaseName) -> Phase:
        return next(phase for phase in self.phases if phase.name is name)

    def phase_start_seconds(self, name: PhaseName) -> float:
        start = 0.0
        for phase in self.phases:
            if phase.name is name:
                return start
            start += phase.duration_seconds
        raise KeyError(name)

    def injection_ttl_seconds(self) -> int:
        """주입 TTL: 주입 시작부터 해제 예정 시각(remove 시작)까지 + 여유. 실행기 비정상 종료 시 자동 만료."""
        active = self.phase(PhaseName.INJECT).duration_seconds + self.phase(PhaseName.HOLD).duration_seconds
        return math.ceil(active + self.ttl_margin_seconds)

    def total_seconds(self) -> float:
        return sum(phase.duration_seconds for phase in self.phases)

    def load_schedule(self) -> LoadSchedule:
        return LoadSchedule.uniform(self.load.rps, self.total_seconds(), self.load.window_seconds)

    def window_phases(self) -> dict[str, list[str]]:
        """관측 구간마다 겹치는 단계 목록 (정답 파일 전용)."""
        mapping: dict[str, list[str]] = {}
        for window in self.load_schedule().windows:
            mapping[window.window_id] = [
                phase.name.value
                for phase in self.phases
                if (start := self.phase_start_seconds(phase.name)) < window.end_seconds - _EPSILON
                and window.start_seconds < start + phase.duration_seconds - _EPSILON
            ]
        return mapping

    def with_overrides(self, phase_seconds: float | None = None, rps: float | None = None) -> Scenario:
        """짧은 확인 실행용 단계 길이·RPS 일괄 변경."""
        phases = self.phases
        if phase_seconds is not None:
            phases = tuple(Phase(phase.name, phase_seconds) for phase in self.phases)
        load = replace(self.load, rps=rps) if rps is not None else self.load
        return replace(self, phases=phases, load=load)
