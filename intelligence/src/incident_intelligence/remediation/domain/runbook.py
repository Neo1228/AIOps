"""runbook 목록 (P8-02): 일치 조건·조치·되돌림·확인·자율도 상한·영향 범위.

| 항목 | 규칙 |
| --- | --- |
| 일치 | 장애 원인 서비스 = `service` 이고 장애 감지 신호 중 1개 이상 ∈ `signals` |
| 적용 조건 | `check` 있으면 조치 전 확인 (SSM 파라미터 값 ≠ 기준값 또는 기준값 미만). 미충족·확인 실패 = 다음 runbook |
| 선택 | 목록 순서 첫 일치 runbook. 없음 = 사람 호출 (L1) |
| 조치 | 대상 시스템 운영 기능 호출 1건 (SSM 파라미터, HTTP 운영 API) |
| 되돌림 | 확인 실패 시 실행. `ssm-restore` = 조치 전 값 복원. 없음 = 사람 호출만 |
| 확인 | 조치 후 `verify_seconds` 안에 장애 감지 신호 전부 감지 임계 미만 |
| 자율도 | `autonomy` = 이 runbook의 최대 등급 (정책 `policy.autonomy`가 근거 신뢰도 상한과 비교) |
| 사전 승인 | `requires_approval = false` + 되돌림 가능(`rollback` 필수 불변식) + 서비스 범위 → 이력 0건 또는 최신 VERIFIED에서 L3, 최신 실행 실패는 L2 |
| 구조적 사전 승인 | `requires_approval` 미지정 + `derives_preapproval()`(서비스 범위·적용 조건 `check`·SSM 값 지정만·전부 값 복원 되돌림) + 정책의 근거 보강 조건 → 사전 승인과 같은 L3. `requires_approval = true` = 운영자 승인 요구(항상 L2, 구조 조건 무시) |

조치 이름 = 메커니즘 (예: 풀 크기 상향). 장애 원인 라벨·실험 식별자 미사용, 장애 주입 관리 API 호출 금지 (R4, make lint-guardrails).
"""

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import IntEnum, StrEnum


class Level(IntEnum):
    """자율도 (ROADMAP Phase 8): L0 관찰, L1 제안(사람 호출), L2 승인 후 조치, L3 자율 조치."""

    L0 = 0
    L1 = 1
    L2 = 2
    L3 = 3

    @classmethod
    def parse(cls, text: str) -> "Level":
        try:
            return cls[text.upper()]
        except KeyError:
            raise ValueError(f"자율도는 L0~L3: {text}") from None


class StepKind(StrEnum):
    HTTP = "http"  # 관리 API 호출 (endpoint 이름 + method + path)
    SSM_PUT = "ssm-put"  # SSM 파라미터 값 지정 (조치 전 값 saved 보관)
    SSM_RESTORE = "ssm-restore"  # saved의 조치 전 값 복원 (되돌림 전용)


@dataclass(frozen=True)
class Step:
    kind: StepKind
    endpoint: str | None = None  # HTTP: 목록 [endpoints] 이름
    method: str | None = None
    path: str | None = None
    parameter: str | None = None  # SSM 파라미터 이름
    value: str | None = None  # SSM_PUT 값

    def __post_init__(self) -> None:
        match self.kind:
            case StepKind.HTTP:
                if not (self.endpoint and self.method and self.path):
                    raise ValueError("http 단계는 endpoint·method·path 필수")
            case StepKind.SSM_PUT:
                if not (self.parameter and self.value is not None):
                    raise ValueError("ssm-put 단계는 parameter·value 필수")
            case StepKind.SSM_RESTORE:
                if not self.parameter:
                    raise ValueError("ssm-restore 단계는 parameter 필수")

    def describe(self) -> str:
        if self.kind is StepKind.HTTP:
            return f"{self.method} {self.endpoint}{self.path}"
        return f"{self.kind.value} {self.parameter}" + (f"={self.value}" if self.value is not None else "")


@dataclass(frozen=True)
class Check:
    """적용 조건: SSM 파라미터 현재 값 비교. `differs_from`(≠) 또는 `below`(수치 <) 중 1개."""

    parameter: str
    differs_from: str | None = None
    below: str | None = None

    def __post_init__(self) -> None:
        if (self.differs_from is None) == (self.below is None):
            raise ValueError("적용 조건은 differs_from 또는 below 중 1개")

    def matches(self, value: str) -> bool:
        if self.below is None:
            return value != self.differs_from
        try:
            return float(value) < float(self.below)
        except ValueError:
            return False


@dataclass(frozen=True)
class Runbook:
    name: str
    description: str
    service: str
    signals: frozenset[str]
    actions: tuple[Step, ...]
    autonomy: Level
    blast_radius: str  # 영향 범위 (예: service = 서비스 1개, instance = 인스턴스 1개)
    reversible: bool  # 조치 되돌림 가능 여부
    verify_seconds: float
    rollback: tuple[Step, ...] | None = None
    check: Check | None = None
    # false = 운영자 사전 승인(되돌림 가능·서비스 범위), true = 운영자 승인 요구(항상 L2),
    # None(미지정) = 구조 조건으로 판단(`derives_preapproval`, 정책 `structural_preapproval`)
    requires_approval: bool | None = None
    verify_signals: frozenset[str] = frozenset()  # 확인 대상 신호 한정. 빈 값 = 장애 신호 전부

    def __post_init__(self) -> None:
        if not self.actions:
            raise ValueError(f"{self.name}: actions 1개 이상")
        if self.reversible and not self.rollback:
            raise ValueError(f"{self.name}: 되돌림 가능 표시에는 rollback 필수")
        if self.rollback:
            put_parameters = {step.parameter for step in self.actions if step.kind is StepKind.SSM_PUT}
            restore_parameters = {
                step.parameter for step in self.rollback if step.kind is StepKind.SSM_RESTORE
            }
            if not restore_parameters <= put_parameters:
                raise ValueError(f"{self.name}: rollback ssm-restore는 같은 파라미터 ssm-put 조치만")
        if not self.signals:
            raise ValueError(f"{self.name}: signals 1개 이상")
        if self.verify_signals - self.signals:
            raise ValueError(f"{self.name}: verify_signals는 signals의 부분집합")
        if self.verify_seconds <= 0:
            raise ValueError(f"{self.name}: verify_seconds는 0 초과")

    def restores_state(self) -> bool:
        """조치가 SSM 값 지정뿐이고 되돌림이 지정한 파라미터 전부를 조치 전 값으로 복원 (정확한 상태 복원 가능)."""
        if not self.reversible or not self.rollback:
            return False
        if any(step.kind is not StepKind.SSM_PUT for step in self.actions):
            return False
        if any(step.kind is not StepKind.SSM_RESTORE for step in self.rollback):
            return False
        put = {step.parameter for step in self.actions}
        return put == {step.parameter for step in self.rollback}

    def derives_preapproval(self) -> bool:
        """운영자 선언 없이 사전 승인 후보가 되는 구조 조건: 서비스 범위 + 적용 조건(조치 전 확인) + 정확한 상태 복원."""
        return self.blast_radius == "service" and self.check is not None and self.restores_state()

    def fingerprint(self) -> str:
        """정의 지문: 이름·서비스·신호·단계·적용 조건·등급·확인 시간. 값이 바뀌면 지문도 바뀜."""
        payload = {
            "name": self.name,
            "service": self.service,
            "signals": sorted(self.signals),
            "verify_signals": sorted(self.verify_signals),
            "actions": [_step_payload(step) for step in self.actions],
            "rollback": None if self.rollback is None else [_step_payload(step) for step in self.rollback],
            "check": None
            if self.check is None
            else {
                "parameter": self.check.parameter,
                "differs_from": self.check.differs_from,
                "below": self.check.below,
            },
            "autonomy": int(self.autonomy),
            "blast_radius": self.blast_radius,
            "reversible": self.reversible,
            "verify_seconds": self.verify_seconds,
            "requires_approval": self.requires_approval,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def matches(self, root_service: str | None, signals: Iterable[str]) -> bool:
        return root_service == self.service and bool(self.signals & set(signals))


def _step_payload(step: Step | None) -> dict[str, str | None] | None:
    if step is None:
        return None
    return {
        "kind": step.kind.value,
        "endpoint": step.endpoint,
        "method": step.method,
        "path": step.path,
        "parameter": step.parameter,
        "value": step.value,
    }


@dataclass(frozen=True)
class Catalog:
    runbooks: tuple[Runbook, ...]
    endpoints: Mapping[str, str]

    def __post_init__(self) -> None:
        names = [runbook.name for runbook in self.runbooks]
        if len(names) != len(set(names)):
            raise ValueError("runbook 이름 중복")
        for runbook in self.runbooks:
            for step in (*runbook.actions, *(runbook.rollback or ())):
                if step is not None and step.kind is StepKind.HTTP and step.endpoint not in self.endpoints:
                    raise ValueError(f"{runbook.name}: endpoint 미정의 {step.endpoint}")

    def candidates(self, root_service: str | None, signals: Iterable[str]) -> list[Runbook]:
        wanted = set(signals)
        return [runbook for runbook in self.runbooks if runbook.matches(root_service, wanted)]

    def get(self, name: str) -> Runbook:
        return next(runbook for runbook in self.runbooks if runbook.name == name)
