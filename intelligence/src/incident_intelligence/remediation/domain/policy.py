"""자율도 정책 (P8-02): 조치 등급 = min(runbook 등급, 근거 신뢰도 상한). 규칙 기반 (R5).

| 근거 신뢰도 | 원인 서명 | 상한 |
| --- | --- | --- |
| 충분 (STRONG) | 반복 (REPEAT: 같은 서명의 이전 장애 존재) + 이 runbook의 검증 완료 이력 | L3 자율 조치 |
| 충분 (STRONG) | 신규 (NEW) 또는 이 runbook 검증 이력 0건 | L2 승인 후 조치 |
| 충분 (STRONG) | 사전 승인 runbook(`requires_approval = false`, 되돌림 가능·서비스 범위), 실행 이력 0건 또는 최신 VERIFIED | L3 자율 조치 |
| 충분 (STRONG) | 같은 서명·runbook의 최신 실행이 실패·되돌림 | L2 승인 후 조치 |
| 부족 (INSUFFICIENT) | 무관 | L1 제안 (사람 호출) |

| 근거 신뢰도 | 조건 (장애 구성 알림 기준, 근거 등급 = `fault_correlation.evidence_class`: 포화 > 오류 > 지연) |
| --- | --- |
| STRONG | 원인 서명의 최고 등급 지지 알림 ≥ `MIN_SUPPORT` 그리고 같은 등급 이상 다른 서명 지지 알림 수보다 많음 |
| INSUFFICIENT | 그 밖 (원인 후보 없음, 지지 알림 부족, 같은 등급 경쟁 후보 동수 이상) |

runbook 없음 = L1 (사람 호출 + 분석 보고). 상수 = 초기값 (EXP-0014에서 측정 대상).
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import StrEnum

from incident_intelligence.monitoring.domain.fault_correlation import (
    AlertRef,
    Fault,
    FaultMember,
    evidence_class,
    signature_of,
)
from incident_intelligence.remediation.domain.runbook import Level

MIN_SUPPORT = 2


class Confidence(StrEnum):
    STRONG = "STRONG"
    INSUFFICIENT = "INSUFFICIENT"


class Novelty(StrEnum):
    NEW = "NEW"
    REPEAT = "REPEAT"


def confidence_of(signature: str | None, alerts: Sequence[AlertRef]) -> Confidence:
    if signature is None:
        return Confidence.INSUFFICIENT
    support = [evidence_class(alert) for alert in alerts if signature_of(alert.root_cause) == signature]
    top = max(support, default=-1)
    if top < 0 or support.count(top) < MIN_SUPPORT:
        return Confidence.INSUFFICIENT
    rivals: dict[str, int] = {}
    for alert in alerts:
        other = signature_of(alert.root_cause)
        if other is not None and other != signature and evidence_class(alert) >= top:
            rivals[other] = rivals.get(other, 0) + 1
    if support.count(top) <= max(rivals.values(), default=0):
        return Confidence.INSUFFICIENT
    return Confidence.STRONG


def confidence_cap(
    confidence: Confidence,
    novelty: Novelty,
    runbook_verified: bool,
    requires_approval: bool,
    reversible: bool,
    blast_radius: str,
    has_history: bool,
) -> Level:
    if confidence is Confidence.INSUFFICIENT:
        return Level.L1
    preapproved = not requires_approval and reversible and blast_radius == "service"
    if preapproved and (not has_history or runbook_verified):
        return Level.L3  # 사전 승인 runbook: 이력 0건 또는 최신 VERIFIED (최신 실패 = L2)
    if novelty is Novelty.REPEAT and runbook_verified:
        return Level.L3
    return Level.L2


def autonomy(
    runbook_level: Level | None,
    confidence: Confidence,
    novelty: Novelty,
    runbook_verified: bool,
    requires_approval: bool = True,
    reversible: bool = False,
    blast_radius: str = "",
    has_history: bool = False,
) -> Level:
    cap = confidence_cap(
        confidence, novelty, runbook_verified, requires_approval, reversible, blast_radius, has_history
    )
    return min(runbook_level if runbook_level is not None else Level.L1, cap)


def lead_evidence(signature: str, alerts: Sequence[AlertRef]) -> int:
    """대표 서명 지지 알림의 최고 근거 등급 (포화 2, 오류 1, 지연 0, 없음 −1)."""
    return max(
        (evidence_class(alert) for alert in alerts if signature_of(alert.root_cause) == signature),
        default=-1,
    )


def plan_deferred(fault: Fault, lead: FaultMember, now: datetime, evidence_window: timedelta) -> bool:
    """조치 계획 보류 여부: 대표 감지 후 `evidence_window`까지 근거 누적·포화 근거 도착 대기.

    - 근거 부족(`INSUFFICIENT`): 같은 장애의 후속 알림 상관 대기
    - 대표 서명에 포화 근거 없음: 포화 근거 도착 대기 (USE 순서, 지연·호출 측 오류 선점 방지)
    """
    if now >= fault.primary.detected_at + evidence_window:
        return False
    signature = lead.signature
    if confidence_of(signature, fault.alerts) is Confidence.INSUFFICIENT:
        return True
    return signature is not None and lead_evidence(signature, fault.alerts) < 2
