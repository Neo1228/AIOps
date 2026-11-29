"""사람 호출 정책과 자동 결정 감사 기록 (P7-02). 규칙 기반, LLM 미사용 (AGENTS.md R5).

원인 서명(signature) = a7 원인 후보 키(`서비스 연산 오류유형`). 이상 계열·서비스가 달라도 같은 원인이면 같은 서명.

| 대상 | 조건 | 결정 |
| --- | --- | --- |
| Incident | 서명이 감사 기록에 처음 | PAGE (`NEW_SIGNATURE`): 사람 호출 + 분석 보고 |
| Incident | 같은 서명의 이전 Incident 존재 | AUTO_CLOSE (`REPEAT_SIGNATURE`): 호출 생략, 보고만 기록 (repeat_of = 서명 최초 Incident) |
| 판단 보류(DEFERRED) 알림 그룹 | 원인 후보 없음 (근거 부족·근거 충돌) | PAGE (`DEFERRED`), 그룹당 1회 |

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


class Reason(StrEnum):
    NEW_SIGNATURE = "NEW_SIGNATURE"
    REPEAT_SIGNATURE = "REPEAT_SIGNATURE"
    DEFERRED = "DEFERRED"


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

    def __post_init__(self) -> None:
        if (self.stage is Stage.DETECT) != (self.action is Action.ALERT):
            raise ValueError("DETECT 단계만 ALERT")
        if (self.action is Action.AUTO_CLOSE) != (self.repeat_of is not None):
            raise ValueError("AUTO_CLOSE만 repeat_of 필수")

    @property
    def pages_human(self) -> bool:
        return self.action is Action.PAGE


def incident_subject(incident_id: UUID) -> str:
    return f"incident:{incident_id}"


def deferred_subject(group_key: str) -> str:
    return f"deferred:{group_key}"


def triage_incident(first_seen: UUID | None) -> tuple[Action, Reason]:
    """first_seen = 같은 서명의 이전 Incident (감사 기록 기준)."""
    if first_seen is None:
        return Action.PAGE, Reason.NEW_SIGNATURE
    return Action.AUTO_CLOSE, Reason.REPEAT_SIGNATURE
