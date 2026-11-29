"""Evidence Validator (P4-02): 근거 ID 유효성과 가설 지지 여부. 일반 코드, LLM 미사용 (AGENTS.md R5, PROJECT.md §11.1).

| 검사 | 규칙 | 불통과 사유 |
| --- | --- | --- |
| 근거 ID 존재 | 인용 ID 전부 이번 실행 도구 결과에 존재 | `unknown_evidence_ids` |
| 가설 지지 | 인용 근거 중 가설 서비스를 가리키는 이상 근거 ≥ 1건 | `no_supporting_evidence` |
| 근거 강도 | 지지 근거 중 STRONG(trace·span·지표) ≥ 1건 (로그·변경만으로 확정 금지) | `weak_evidence_only` |
| 상충 | 검증 통과 가설 중 다른 서비스 가설의 확신도 ≥ 1순위 − 0.2 | 판단 보류 `conflicting_hypotheses` |

검증 통과 가설 없음 → 판단 보류 `insufficient_evidence`.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from incident_intelligence.investigation.domain.finding import Finding
from incident_intelligence.investigation.domain.plan import Hypothesis

CONFLICT_MARGIN = 0.2  # 가정값: 확신도 차 0.2 미만의 서로 다른 서비스 가설 = 상충

UNKNOWN_EVIDENCE = "unknown_evidence_ids"
NO_SUPPORT = "no_supporting_evidence"
WEAK_ONLY = "weak_evidence_only"
INSUFFICIENT = "insufficient_evidence"
CONFLICT = "conflicting_hypotheses"
NO_HYPOTHESIS = "no_hypothesis"


@dataclass(frozen=True)
class HypothesisCheck:
    hypothesis: Hypothesis
    valid_ids: tuple[str, ...]
    unknown_ids: tuple[str, ...]
    supporting_ids: tuple[str, ...]
    strong_ids: tuple[str, ...]

    @property
    def reason(self) -> str | None:
        if self.unknown_ids:
            return UNKNOWN_EVIDENCE
        if not self.supporting_ids:
            return NO_SUPPORT
        if not self.strong_ids:
            return WEAK_ONLY
        return None

    @property
    def verified(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class Validation:
    verdict_completed: bool
    chosen: HypothesisCheck | None
    checks: tuple[HypothesisCheck, ...]
    reason: str | None  # 판단 보류 사유

    @property
    def unverified(self) -> tuple[HypothesisCheck, ...]:
        return tuple(check for check in self.checks if not check.verified)


def check_hypothesis(hypothesis: Hypothesis, findings: Mapping[str, Finding]) -> HypothesisCheck:
    cited = list(dict.fromkeys(hypothesis.evidence_ids))
    valid = [ref for ref in cited if ref in findings]
    supporting = [ref for ref in valid if findings[ref].supports(hypothesis.service)]
    strong = [ref for ref in supporting if findings[ref].kind.strong]
    return HypothesisCheck(
        hypothesis,
        tuple(valid),
        tuple(ref for ref in cited if ref not in findings),
        tuple(supporting),
        tuple(strong),
    )


def validate(hypotheses: Iterable[Hypothesis], findings: Mapping[str, Finding]) -> Validation:
    checks = tuple(check_hypothesis(hypothesis, findings) for hypothesis in hypotheses)
    if not checks:
        return Validation(False, None, checks, NO_HYPOTHESIS)
    verified = sorted(
        (check for check in checks if check.verified),
        key=lambda check: -check.hypothesis.confidence,
    )
    if not verified:
        return Validation(False, None, checks, INSUFFICIENT)
    top = verified[0]
    rivals = [
        check
        for check in verified[1:]
        if check.hypothesis.service != top.hypothesis.service
        and check.hypothesis.confidence >= top.hypothesis.confidence - CONFLICT_MARGIN
    ]
    if rivals:
        return Validation(False, top, checks, CONFLICT)
    return Validation(True, top, checks, None)
