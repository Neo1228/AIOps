"""실행별 정답(evaluation/ground-truth/<run_id>.json)과 Event 정답 라벨.

라벨 규칙 (docs/guides/evaluation.md §2):
- 정답 구간 = inject 단계 시작 ~ remove 단계 시작 + 유예(진행 중 요청의 응답 지연 흡수).
  유예 = 실행별 부하 생성기 응답 대기 상한(정답 파일 `load.client_timeout_seconds`)
- 정답 구간 안 Event: 정책 거절 시나리오(S01·S02) → POLICY, 그 밖 → 원인 라벨(시나리오 ID)
- 정답 구간 밖 Event: NOISE

변경 추적 정답 (Phase 3, docs/guides/evaluation.md §6): 원인 변경 = 설정 변경 주입(`config.parameter`)의 적용 응답
(파라미터 이름·SSM 버전·변경 시각). 무관 변경(decoy)은 분리 키에만 사용
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import MappingProxyType

POLICY = "POLICY"
NOISE = "NOISE"
NON_CAUSE_LABELS = frozenset({POLICY, NOISE})
# PROJECT.md §4.3: S01 정상 입력 오류, S02 정상 비즈니스 정책 거절 → 장애 아님
POLICY_SCENARIO_IDS = frozenset({"S01", "S02"})
# 정답 파일에 부하 생성기 응답 대기 상한(`load.client_timeout_seconds`) 기록이 없는 실행(기록 도입 전)의 유예.
# 기록 도입 전 실행의 응답 대기 상한: 전부 30초 (부하 생성기 최초 구현 이후 변경 없음)
DEFAULT_LABEL_GRACE_SECONDS = 30.0
COMPLETED = "completed"
PRECONDITION_KEY_PREFIX = "pre:"
DECOY_KEY_PREFIX = "decoy:"
CONFIG_CHANGE_MECHANISM = "config.parameter"
# 버전 없는 변경 기록의 같은 변경 판정 허용 시각 차(초)
CHANGE_TIME_TOLERANCE_SECONDS = 1.0


class GroundTruthError(ValueError):
    pass


@dataclass(frozen=True)
class InjectionCondition:
    """메커니즘·파라미터 조건. 주입과 사전 조건(실행 전 설정 변경) 공용."""

    mechanism: str
    params: Mapping[str, float | int | str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))

    def key(self) -> str:
        params = ",".join(f"{name}={_number(value)}" for name, value in sorted(self.params.items()))
        return f"{self.mechanism}:{params}"


def _number(value: float | int | str) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def condition_key(
    scenario_id: str,
    injections: Iterable[InjectionCondition],
    preconditions: Iterable[InjectionCondition] = (),
    decoys: Iterable[InjectionCondition] = (),
) -> str:
    """학습·평가 분리 키. 사전 조건 `pre:`, 무관 변경 `decoy:`(파라미터에 `offset_seconds` 포함) 접두.

    사전 조건·무관 변경 없는 실행의 키는 도입 전 형식과 동일.
    """
    return " ".join(
        [
            scenario_id,
            *sorted(i.key() for i in injections),
            *sorted(f"{PRECONDITION_KEY_PREFIX}{p.key()}" for p in preconditions),
            *sorted(f"{DECOY_KEY_PREFIX}{d.key()}" for d in decoys),
        ]
    )


@dataclass(frozen=True)
class CausalChange:
    """원인 변경 1건: 변경 항목(SSM 파라미터 이름), 변경 후 버전, 변경 시각."""

    key: str
    version: int | None
    changed_at: datetime

    def matches(self, key: str, version: int | None, changed_at: datetime) -> bool:
        """같은 변경: 항목 일치 + 버전 일치(양쪽 버전 있을 때) 또는 시각 차 ≤ 허용값(버전 없을 때)."""
        if key != self.key:
            return False
        if version is not None and self.version is not None:
            return version == self.version
        return abs((changed_at - self.changed_at).total_seconds()) <= CHANGE_TIME_TOLERANCE_SECONDS


@dataclass(frozen=True)
class RunTruth:
    """정답 파일 1개. 단계 시각은 실행기 기록 사건(`phase_started`) 기준."""

    run_id: str
    scenario_id: str
    root_cause_service: str
    injections: tuple[InjectionCondition, ...]
    started_at: datetime
    inject_started_at: datetime
    remove_started_at: datetime
    status: str
    cleanup_verified: bool
    preconditions: tuple[InjectionCondition, ...] = ()
    # remove 직전 발사 요청의 오류 기록 상한 = 그 실행의 부하 생성기 응답 대기 상한
    label_grace_seconds: float = DEFAULT_LABEL_GRACE_SECONDS
    decoys: tuple[InjectionCondition, ...] = ()
    causal_change: CausalChange | None = None

    def __post_init__(self) -> None:
        if not self.inject_started_at <= self.remove_started_at:
            raise GroundTruthError(f"{self.run_id}: inject must start before remove")
        if self.label_grace_seconds < 0:
            raise GroundTruthError(f"{self.run_id}: label grace must be >= 0")

    @property
    def is_policy(self) -> bool:
        return self.scenario_id in POLICY_SCENARIO_IDS

    @property
    def cause_label(self) -> str:
        """실행 전체의 정답 원인. 정책 거절 시나리오는 POLICY."""
        return POLICY if self.is_policy else self.scenario_id

    def condition_key(self) -> str:
        """학습·평가 분리 단위: 시나리오 ID + 주입 메커니즘·파라미터 + 사전 조건 + 무관 변경 (단계 길이·RPS 무관)."""
        return condition_key(self.scenario_id, self.injections, self.preconditions, self.decoys)

    @property
    def label_end(self) -> datetime:
        return self.remove_started_at + timedelta(seconds=self.label_grace_seconds)

    def invalid_reason(self) -> str | None:
        if self.status != COMPLETED:
            return f"status={self.status}"
        if not self.cleanup_verified:
            return "cleanup_verified=false"
        return None

    def label_at(self, observed_at: datetime, grace_seconds: float | None = None) -> str:
        """grace_seconds: 실행별 유예(`label_grace_seconds`) 대신 쓸 값. None이면 실행별 유예."""
        grace = self.label_grace_seconds if grace_seconds is None else grace_seconds
        label_end = self.remove_started_at + timedelta(seconds=grace)
        if self.inject_started_at <= observed_at < label_end:
            return self.cause_label
        return NOISE
