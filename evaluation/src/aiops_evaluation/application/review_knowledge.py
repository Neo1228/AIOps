"""지식 후보 검토 대역 (Phase 6 P6-01·P6-02): 학습 분리(train) 실행 출처만 정답과 대조해 승인·기각 결정 생성.

PROJECT.md §8.3 "담당자 검토 → 검증 통과 지식만 활성"의 Phase 6 측정용 대역. 분석 시스템은 결정 파일(승인·기각·사유)만
읽음 → 정답 데이터는 평가기 안에만 존재 (AGENTS.md R4). 평가 분리(eval) 실행은 검토 근거로 사용 금지(측정 대상 오염 차단).

| 종류 | 승인 (출처 전부 대조 가능할 때) | 기각 |
| --- | --- | --- |
| EPISODE·STRATEGY | 출처 Investigation 확정 원인 = 정답 원인 서비스 (전부) | 하나라도 불일치 (`source_cause_incorrect`) |
| REFUTATION | 기각 서비스 ≠ 정답 원인 서비스 (전부) | 기각 서비스가 정답 원인 (`refuted_service_is_cause`) |

- 결정 없음(`unreviewed` 사유별): CANDIDATE 아님, 출처 중 하나라도 정답 없음·무효·정책 거절·train 밖·정답 구간 밖
- 정답 구간: Incident 시작 ∈ [inject 시작, remove 시작 + 유예) (Investigation 평가와 같은 기준)
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from aiops_evaluation.application.evaluate_investigations import (
    NO_GROUND_TRUTH,
    OUTSIDE_FAULT_INTERVAL,
    POLICY_RUN,
)
from aiops_evaluation.domain.ground_truth import RunTruth
from aiops_evaluation.domain.knowledge import CandidateSource, KnowledgeCandidate, ReviewDecision
from aiops_evaluation.domain.split import Split, split_of

REVIEWER = "train-split-reviewer-standin"
NOT_CANDIDATE = "not a candidate"
OUTSIDE_TRAIN_SPLIT = "outside train split"


@dataclass(frozen=True)
class KnowledgeReviewReport:
    reviewer: str
    candidates: int
    approved: Mapping[str, int]  # 종류별
    rejected: Mapping[str, int]
    unreviewed: Mapping[str, int]  # 사유별
    decisions: tuple[ReviewDecision, ...] = field(default_factory=tuple)


def _unreviewable(
    source: CandidateSource,
    truths: Mapping[str, RunTruth],
    grace_seconds: float | None,
    unusable: Mapping[str, str],
) -> str | None:
    truth = truths.get(source.run_id)
    if truth is None:
        return unusable.get(source.run_id, NO_GROUND_TRUTH)
    if (reason := truth.invalid_reason()) is not None:
        return reason
    if truth.is_policy:
        return POLICY_RUN
    if split_of(truth.condition_key()) is not Split.TRAIN:
        return OUTSIDE_TRAIN_SPLIT
    grace = truth.label_grace_seconds if grace_seconds is None else grace_seconds
    if (
        not truth.inject_started_at
        <= source.incident_started_at
        < truth.remove_started_at + timedelta(seconds=grace)
    ):
        return OUTSIDE_FAULT_INTERVAL
    return None


def _decide(candidate: KnowledgeCandidate, truths: Mapping[str, RunTruth]) -> ReviewDecision:
    expected = [truths[source.run_id].root_cause_service for source in candidate.sources]
    if candidate.kind == "REFUTATION":
        approved = all(candidate.claim_service != service for service in expected)
        reason = "refuted_service_not_cause" if approved else "refuted_service_is_cause"
    else:
        approved = all(
            source.root_cause_service == service
            for source, service in zip(candidate.sources, expected, strict=True)
        )
        reason = "source_cause_correct" if approved else "source_cause_incorrect"
    outcome = "APPROVED" if approved else "REJECTED"
    return ReviewDecision(candidate.knowledge_id, candidate.version, outcome, REVIEWER, reason)


def review_knowledge(
    candidates: Iterable[KnowledgeCandidate],
    truths: Mapping[str, RunTruth],
    grace_seconds: float | None = None,
    unusable_runs: Mapping[str, str] | None = None,
) -> KnowledgeReviewReport:
    approved: Counter[str] = Counter()
    rejected: Counter[str] = Counter()
    unreviewed: Counter[str] = Counter()
    decisions: list[ReviewDecision] = []
    total = 0
    for candidate in candidates:
        total += 1
        if candidate.status != "CANDIDATE":
            unreviewed[NOT_CANDIDATE] += 1
            continue
        reasons = [
            _unreviewable(source, truths, grace_seconds, unusable_runs or {}) for source in candidate.sources
        ]
        blocking = next((reason for reason in reasons if reason is not None), None)
        if blocking is not None:
            unreviewed[blocking] += 1
            continue
        decision = _decide(candidate, truths)
        (approved if decision.outcome == "APPROVED" else rejected)[candidate.kind] += 1
        decisions.append(decision)
    return KnowledgeReviewReport(
        reviewer=REVIEWER,
        candidates=total,
        approved=dict(sorted(approved.items())),
        rejected=dict(sorted(rejected.items())),
        unreviewed=dict(sorted(unreviewed.items())),
        decisions=tuple(decisions),
    )
