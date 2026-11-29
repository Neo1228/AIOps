"""자율도 정책 (P8-02): 조치 등급 = min(runbook 등급, 근거 신뢰도 상한). 규칙 기반 (R5).

| 근거 신뢰도 | 원인 서명 | 상한 |
| --- | --- | --- |
| 충분 (STRONG) | 반복 (REPEAT: 같은 서명의 이전 장애 존재) | L3 자율 조치 |
| 충분 (STRONG) | 신규 (NEW) | L2 승인 후 조치 |
| 부족 (INSUFFICIENT) | 무관 | L1 제안 (사람 호출) |

| 근거 신뢰도 | 조건 (장애 구성 알림 기준) |
| --- | --- |
| STRONG | 원인 서비스 지지 알림 ≥ `MIN_SUPPORT` 그리고 원인 후보 있는 알림 중 비율 ≥ `MIN_SHARE` |
| INSUFFICIENT | 그 밖 (원인 후보 없음, 지지 알림 부족, 다른 서비스 후보 우세) |

runbook 없음 = L1 (사람 호출 + 분석 보고). 상수 = 가정값 (EXP-0014에서 측정 대상).
"""

from collections.abc import Sequence
from enum import StrEnum

from incident_intelligence.monitoring.domain.fault_correlation import AlertRef, root_service_of
from incident_intelligence.remediation.domain.runbook import Level

MIN_SUPPORT = 2
MIN_SHARE = 0.5


class Confidence(StrEnum):
    STRONG = "STRONG"
    INSUFFICIENT = "INSUFFICIENT"


class Novelty(StrEnum):
    NEW = "NEW"
    REPEAT = "REPEAT"


def confidence_of(root_service: str | None, alerts: Sequence[AlertRef]) -> Confidence:
    evidenced = [alert for alert in alerts if alert.root_cause]
    support = [alert for alert in evidenced if root_service_of(alert.root_cause) == root_service]
    if root_service is None or len(support) < MIN_SUPPORT or len(support) < MIN_SHARE * len(evidenced):
        return Confidence.INSUFFICIENT
    return Confidence.STRONG


def confidence_cap(confidence: Confidence, novelty: Novelty) -> Level:
    if confidence is Confidence.INSUFFICIENT:
        return Level.L1
    return Level.L3 if novelty is Novelty.REPEAT else Level.L2


def autonomy(runbook_level: Level | None, confidence: Confidence, novelty: Novelty) -> Level:
    cap = confidence_cap(confidence, novelty)
    return min(runbook_level if runbook_level is not None else Level.L1, cap)
