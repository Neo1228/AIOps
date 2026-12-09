"""자율도 정책 (P8-02): 조치 등급 = min(runbook 등급, 근거 신뢰도 상한). 규칙 기반 (R5).

| 근거 신뢰도 | 원인 서명 | 상한 |
| --- | --- | --- |
| 충분 (STRONG) | 반복 (REPEAT: 같은 서명의 이전 장애 존재) + 이 runbook의 검증 완료 이력 | L3 자율 조치 |
| 충분 (STRONG) | 신규 (NEW) 또는 이 runbook 검증 이력 0건 | L2 승인 후 조치 |
| 충분 (STRONG) | 사전 승인 runbook(`requires_approval = false`, 되돌림 가능·서비스 범위), 실행 이력 0건 또는 최신 VERIFIED | L3 자율 조치 |
| 충분 (STRONG) | 구조적 사전 승인 runbook(`requires_approval` 미지정, 아래 조건), 실행 이력 0건 또는 최신 VERIFIED | L3 자율 조치 |
| 충분 (STRONG) | 같은 서명·runbook의 최신 실행이 실패·되돌림 | L2 승인 후 조치 |
| 부족 (INSUFFICIENT) | 무관 | L1 제안 (사람 호출) |

| 근거 신뢰도 | 조건 (장애 구성 알림 기준, 근거 등급 = `fault_correlation.evidence_class`: 포화 > 오류 > 지연) |
| --- | --- |
| STRONG | 원인 서명의 최고 등급 지지 알림 ≥ `MIN_SUPPORT` 그리고 같은 등급 이상 다른 서명 지지 알림 수보다 많음 |
| INSUFFICIENT | 그 밖 (원인 후보 없음, 지지 알림 부족, 같은 등급 경쟁 후보 동수 이상) |

| 구조적 사전 승인 (ADR-0072, 첫 발생 승인 축소) | 조건 (전부 충족, 미충족 = 기존대로 L2) |
| --- | --- |
| runbook 구조 | `Runbook.derives_preapproval()`: 서비스 범위, 적용 조건(`check`) 있음, 조치가 SSM 값 지정뿐, 되돌림이 같은 파라미터 전부 복원 |
| 확인 | 확인 대상 신호 1개 이상 (조치 후 신호 정상 확인 불가 시 L2) |
| 근거 보강 | 대표 서명 지지 알림에 포화 근거(`evidence_class` 2) 있음. 오류·지연 근거만 = L2 (USE 순서: 호출 측 오류 선점 방지) |
| 운영자 선언 | `requires_approval = true` = 구조 조건 무시하고 항상 L2. `false` = 기존 사전 승인(구조 조건 불요) |

확인 실패 시 자동 되돌림 후 사람 호출은 등급과 무관하게 `RunRemediation._verify`가 수행 (되돌림 없는 runbook은 확인 실패 = 호출).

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
from incident_intelligence.remediation.domain.runbook import Level, Runbook

MIN_SUPPORT = 2
SATURATION_EVIDENCE = 2  # `evidence_class` 포화 등급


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


def structural_preapproval(
    runbook: Runbook, signature: str | None, alerts: Sequence[AlertRef], target_count: int
) -> bool:
    """운영자 선언 없는 runbook의 구조적 사전 승인 (ADR-0072): 구조 조건 + 확인 대상 + 포화 근거 보강."""
    if runbook.requires_approval is not None or signature is None or target_count < 1:
        return False
    return runbook.derives_preapproval() and lead_evidence(signature, alerts) >= SATURATION_EVIDENCE


def confidence_cap(
    confidence: Confidence,
    novelty: Novelty,
    runbook_verified: bool,
    requires_approval: bool | None,
    reversible: bool,
    blast_radius: str,
    has_history: bool,
    derived_preapproval: bool = False,
) -> Level:
    if confidence is Confidence.INSUFFICIENT:
        return Level.L1
    declared = requires_approval is False and reversible and blast_radius == "service"
    derived = requires_approval is None and derived_preapproval
    if (declared or derived) and (not has_history or runbook_verified):
        return Level.L3  # 사전 승인 runbook: 이력 0건 또는 최신 VERIFIED (최신 실패 = L2)
    if novelty is Novelty.REPEAT and runbook_verified:
        return Level.L3
    return Level.L2


def autonomy(
    runbook_level: Level | None,
    confidence: Confidence,
    novelty: Novelty,
    runbook_verified: bool,
    requires_approval: bool | None = True,
    reversible: bool = False,
    blast_radius: str = "",
    has_history: bool = False,
    derived_preapproval: bool = False,
) -> Level:
    cap = confidence_cap(
        confidence,
        novelty,
        runbook_verified,
        requires_approval,
        reversible,
        blast_radius,
        has_history,
        derived_preapproval,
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
