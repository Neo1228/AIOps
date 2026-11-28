"""a7 Incident 단위 원인 후보 규칙(`a7-v2`)의 설계 대안 측정 (P2-06, EXP-0008 `## P2-06 설계`).

분석 CLI(`incident_intelligence.cli`)를 규칙 일부만 바꿔 실행. 판정 저장·내보내기·채점은 기존 명령과 동일.

| 변형 | 주 원인 서비스 | 다른 서비스 후보 |
| --- | --- | --- |
| `majority` | 지지(고유 trace 수) 최대, 근거 등급 미사용 | 전부 주 원인 후보로 대체 (시작 시각·충돌 미사용) |
| `earliest` | 시작 시각 최초 후보, 근거 등급 미사용 | 전부 주 원인 후보로 대체 |
| `no-tier` | `a7-v2`에서 근거 등급만 미사용 | `a7-v2`와 동일 |

사용: uv run --project intelligence python experiments/tools/a7_rule_variants.py <변형> classify --method a7 --reset
"""

from __future__ import annotations

import sys

import incident_intelligence.correlation.application.classify_events as classify_events
import incident_intelligence.correlation.domain.incident_root_cause as rule
from incident_intelligence.cli import main

VARIANTS = ("majority", "earliest", "no-tier")


def _untiered(evidence):
    return None if evidence.candidate is None else 0


def _replace_all(self, evidence):
    own = evidence.candidate if evidence is not None else None
    if own is None or self.primary is None:
        return own, None
    if own.service == self.primary.service:
        return own, rule.CandidateSelection.PRIMARY
    return self.primary, rule.CandidateSelection.SECONDARY_SYMPTOM


def _earliest(observations):
    root = rule.incident_root_cause(observations)
    if root.primary is None:
        return root
    first = min(root.candidates.values(), key=lambda support: (support.onset, support.candidate.key))
    return rule.IncidentRootCause(first.candidate, root.candidates, root.services)


def apply(variant: str) -> None:
    rule.evidence_tier = _untiered
    if variant in ("majority", "earliest"):
        rule.IncidentRootCause.resolve = _replace_all
    if variant == "earliest":
        classify_events.incident_root_cause = _earliest


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in VARIANTS:
        sys.exit(f"사용: a7_rule_variants.py {{{','.join(VARIANTS)}}} <분석 CLI 인자…>")
    apply(sys.argv.pop(1))
    sys.exit(main())
