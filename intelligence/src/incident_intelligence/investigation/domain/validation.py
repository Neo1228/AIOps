"""Evidence Validator (P4-02): 근거 ID 유효성과 가설 지지 여부. 일반 코드, LLM 미사용 (AGENTS.md R5, PROJECT.md §11.1).

가설 검사 (순서대로, 첫 불통과 사유 기록):

| 검사 | 규칙 | 불통과 사유 |
| --- | --- | --- |
| 알려진 서비스 | 가설 서비스 ∈ Context·도구 근거에 나온 서비스 (지어낸 이름 차단) | `unknown_service` |
| 근거 ID 존재 | 인용 ID 전부 이번 실행 도구 결과에 존재 | `unknown_evidence_ids` |
| 가설 지지 | 인용 근거 중 가설 서비스를 가리키는 이상 근거 ≥ 1건 | `no_supporting_evidence` |
| 원인 위치 | 가설 서비스 S가 trace 경로(span)에 있고 그 trace의 원인 귀속(a7)이 다른 서비스 T, S 자신의 귀속 trace 없음 → S = 하위 장애 피해자 | `downstream_attributed` |
| 근거 강도 | 지지 근거 중 STRONG(trace·span·지표, 호출 측 증상 제외) ≥ 1건 (로그·변경·클라이언트 timeout만으로 확정 금지) | `weak_evidence_only` |

판정 (검증 통과 가설 기준):

| 조건 | 결과 |
| --- | --- |
| 검증 통과 가설 없음 | 판단 보류 `insufficient_evidence` |
| 규칙 기반 후보(a7-v2) 서비스가 STRONG 근거 ≥ 1건·원인 위치 통과 = 후보 성립, 1순위 = 후보 | 완료 (상충 가설은 후보로 해소) |
| 후보 성립, 후보 서비스 가설이 1순위 − 0.2 이내 | 완료: 후보 서비스 가설 (상충 해소) |
| 후보 성립, 그 밖 (1순위가 후보와 다르고 후보 가설이 멀거나 없음) | 판단 보류 `candidate_conflict` |
| 후보 불성립, 다른 서비스 가설 확신도 ≥ 1순위 − 0.2 | 판단 보류 `conflicting_hypotheses` |
| 그 밖 | 완료: 1순위 |
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from incident_intelligence.investigation.domain.finding import Finding, FindingKind
from incident_intelligence.investigation.domain.plan import Hypothesis

CONFLICT_MARGIN = 0.2  # 초기값: 확신도 차 0.2 미만의 서로 다른 서비스 가설 = 상충

UNKNOWN_SERVICE = "unknown_service"
UNKNOWN_EVIDENCE = "unknown_evidence_ids"
NO_SUPPORT = "no_supporting_evidence"
DOWNSTREAM = "downstream_attributed"
WEAK_ONLY = "weak_evidence_only"
INSUFFICIENT = "insufficient_evidence"
CONFLICT = "conflicting_hypotheses"
CANDIDATE_CONFLICT = "candidate_conflict"
NO_HYPOTHESIS = "no_hypothesis"


@dataclass(frozen=True)
class HypothesisCheck:
    hypothesis: Hypothesis
    valid_ids: tuple[str, ...]
    unknown_ids: tuple[str, ...]
    supporting_ids: tuple[str, ...]
    strong_ids: tuple[str, ...]
    known_service: bool = True
    attribution_ids: tuple[str, ...] = ()  # S를 피해자로 보는 다른 서비스 귀속 trace 근거 ID

    @property
    def reason(self) -> str | None:
        if not self.known_service:
            return UNKNOWN_SERVICE
        if self.unknown_ids:
            return UNKNOWN_EVIDENCE
        if not self.supporting_ids:
            return NO_SUPPORT
        if self.attribution_ids:
            return DOWNSTREAM
        if not self.strong_ids:
            return WEAK_ONLY
        return None

    @property
    def verified(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class CandidateCheck:
    """규칙 기반 후보 서비스의 근거: 도구 결과 전체에서 후보를 가리키는 STRONG 근거와 원인 위치."""

    service: str
    strong_ids: tuple[str, ...]
    attribution_ids: tuple[str, ...]

    @property
    def backed(self) -> bool:
        return bool(self.strong_ids) and not self.attribution_ids


@dataclass(frozen=True)
class Validation:
    verdict_completed: bool
    chosen: HypothesisCheck | None
    checks: tuple[HypothesisCheck, ...]
    reason: str | None  # 판단 보류 사유
    candidate: CandidateCheck | None = None

    @property
    def unverified(self) -> tuple[HypothesisCheck, ...]:
        return tuple(check for check in self.checks if not check.verified)


def downstream_attributions(service: str, findings: Mapping[str, Finding]) -> tuple[str, ...]:
    """S가 경로에 있는 trace 중 원인 귀속이 다른 서비스인 trace 근거 ID. S 자신의 귀속 trace가 있으면 ()."""
    attributed = [finding for finding in findings.values() if finding.kind is FindingKind.TRACE]
    if any(service in finding.services for finding in attributed):
        return ()
    on_path = {
        finding.trace_id
        for finding in findings.values()
        if finding.kind is FindingKind.SPAN and service in finding.services
    }
    return tuple(
        sorted(
            finding.evidence_id
            for finding in attributed
            if finding.trace_id in on_path and service not in finding.services
        )
    )


def known_services(findings: Mapping[str, Finding], extra: Iterable[str] = ()) -> frozenset[str]:
    return frozenset(extra) | frozenset(
        service for finding in findings.values() for service in finding.services
    )


def check_hypothesis(
    hypothesis: Hypothesis, findings: Mapping[str, Finding], known: Collection[str] | None = None
) -> HypothesisCheck:
    cited = list(dict.fromkeys(hypothesis.evidence_ids))
    valid = [ref for ref in cited if ref in findings]
    supporting = [ref for ref in valid if findings[ref].supports(hypothesis.service)]
    strong = [ref for ref in supporting if findings[ref].strong]
    return HypothesisCheck(
        hypothesis,
        tuple(valid),
        tuple(ref for ref in cited if ref not in findings),
        tuple(supporting),
        tuple(strong),
        known_service=hypothesis.service in (known if known is not None else known_services(findings)),
        attribution_ids=downstream_attributions(hypothesis.service, findings),
    )


def check_candidate(service: str, findings: Mapping[str, Finding]) -> CandidateCheck:
    strong = sorted(ref for ref, finding in findings.items() if finding.strong and finding.supports(service))
    return CandidateCheck(service, tuple(strong), downstream_attributions(service, findings))


def validate(
    hypotheses: Iterable[Hypothesis],
    findings: Mapping[str, Finding],
    candidate: str | None = None,
    context_services: Iterable[str] = (),
) -> Validation:
    """candidate = 규칙 기반 후보 서비스(Context), context_services = Context에 나온 서비스 (알려진 서비스 판정)."""
    known = known_services(findings, context_services)
    checks = tuple(check_hypothesis(hypothesis, findings, known) for hypothesis in hypotheses)
    backing = check_candidate(candidate, findings) if candidate else None
    if not checks:
        return Validation(False, None, checks, NO_HYPOTHESIS, backing)
    verified = sorted(
        (check for check in checks if check.verified),
        key=lambda check: -check.hypothesis.confidence,
    )
    if not verified:
        return Validation(False, None, checks, INSUFFICIENT, backing)
    top = verified[0]
    floor = top.hypothesis.confidence - CONFLICT_MARGIN
    if backing is not None and backing.backed:
        if top.hypothesis.service == backing.service:
            return Validation(True, top, checks, None, backing)
        match = next((check for check in verified if check.hypothesis.service == backing.service), None)
        if match is not None and match.hypothesis.confidence >= floor:
            return Validation(True, match, checks, None, backing)
        return Validation(False, top, checks, CANDIDATE_CONFLICT, backing)
    rivals = [
        check
        for check in verified[1:]
        if check.hypothesis.service != top.hypothesis.service and check.hypothesis.confidence >= floor
    ]
    if rivals:
        return Validation(False, top, checks, CONFLICT, backing)
    return Validation(True, top, checks, None, backing)
