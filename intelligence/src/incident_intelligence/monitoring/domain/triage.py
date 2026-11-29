"""사람 호출 정책과 자동 결정 감사 기록 (P7-02, 장애 상관 P8-01). 규칙 기반, LLM 미사용 (AGENTS.md R5).

원인 서명(signature) = a7 원인 후보의 서비스 + 연산 (오류 유형 제외, P8-01: 같은 연산의 timeout·http_500 = 같은 원인).
분류 단위 = 장애 1건 (`fault_correlation`: 같은 장애의 Incident·판단 보류 그룹 → 대표 Incident 1개).

| 대상 | 조건 | 결정 |
| --- | --- | --- |
| 장애 대표 Incident | 서명이 감사 기록에 처음 | PAGE (`NEW_SIGNATURE`): 사람 호출 + 분석 보고 |
| 장애 대표 Incident | 같은 서명의 이전 Incident 존재 | AUTO_CLOSE (`REPEAT_SIGNATURE`): 호출 생략, 보고만 기록 (repeat_of = 서명 최초 Incident) |
| 장애 대표 Incident (조치 단계 연결) | 서명 신규·반복 | REMEDIATE (`NEW_SIGNATURE`·`REPEAT_SIGNATURE`): 호출 여부는 조치 단계(`remediation`) 결정 |
| 진행 중 장애와 겹치는 Incident·판단 보류 그룹 | 시간·경로 겹침 | CORRELATE (`SAME_FAULT`): 호출 없음, correlated_to = 대표 Incident |
| 판단 보류(DEFERRED) 알림 그룹 | 원인 후보 없음 (근거 부족·근거 충돌), 겹치는 장애 없음 | PAGE (`DEFERRED`), 그룹당 1회 |

감사 기록 = 결정 1건당 1행 (`automation_decision`), 감지(ALERT)도 같은 표. 대상(subject)별 1회 (멱등).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class Stage(StrEnum):
    DETECT = "DETECT"
    TRIAGE = "TRIAGE"


class Action(StrEnum):
    ALERT = "ALERT"  # 감지 → 알림 큐 등록 (자동)
    PAGE = "PAGE"  # 사람 호출
    AUTO_CLOSE = "AUTO_CLOSE"  # 반복 원인 자동 종료 (자동)
    CORRELATE = "CORRELATE"  # 진행 중 장애에 연결 (자동, 호출 없음)
    REMEDIATE = "REMEDIATE"  # 조치 단계로 인계 (호출 여부는 조치 단계 결정)


class Reason(StrEnum):
    NEW_SIGNATURE = "NEW_SIGNATURE"
    REPEAT_SIGNATURE = "REPEAT_SIGNATURE"
    DEFERRED = "DEFERRED"
    SAME_FAULT = "SAME_FAULT"


FAULT_ACTIONS = frozenset({Action.PAGE, Action.AUTO_CLOSE, Action.REMEDIATE})


@dataclass(frozen=True)
class AutomationDecision:
    stage: Stage
    subject: str
    action: Action
    reason: str  # DETECT: 신호 이름, TRIAGE: Reason
    actor: str
    decided_at: datetime
    incident_id: UUID | None = None
    group_key: str | None = None
    signature: str | None = None
    repeat_of: UUID | None = None
    detail: Mapping[str, Any] = field(default_factory=dict)
    correlated_to: UUID | None = None

    def __post_init__(self) -> None:
        if (self.stage is Stage.DETECT) != (self.action is Action.ALERT):
            raise ValueError("DETECT 단계만 ALERT")
        if self.action is Action.AUTO_CLOSE and self.repeat_of is None:
            raise ValueError("AUTO_CLOSE는 repeat_of 필수")
        if self.repeat_of is not None and self.action not in (Action.AUTO_CLOSE, Action.REMEDIATE):
            raise ValueError("repeat_of는 AUTO_CLOSE·REMEDIATE만")
        if (self.action is Action.CORRELATE) != (self.correlated_to is not None):
            raise ValueError("CORRELATE만 correlated_to 필수")

    @property
    def pages_human(self) -> bool:
        return self.action is Action.PAGE


def incident_subject(incident_id: UUID) -> str:
    return f"incident:{incident_id}"


def deferred_subject(group_key: str) -> str:
    return f"deferred:{group_key}"


def triage_incident(first_seen: UUID | None, remediate: bool = False) -> tuple[Action, Reason]:
    """first_seen = 같은 서명의 이전 Incident (감사 기록 기준). remediate = 조치 단계 연결 (P8)."""
    reason = Reason.NEW_SIGNATURE if first_seen is None else Reason.REPEAT_SIGNATURE
    if remediate:
        return Action.REMEDIATE, reason
    return (Action.PAGE if first_seen is None else Action.AUTO_CLOSE), reason
