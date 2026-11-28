"""평가 지표 (PROJECT.md §6.5, 정의: docs/guides/evaluation.md §3).

입력은 정답 라벨이 붙은 Event 판정. 지표 계산은 분석 시스템 출력과 정답만 사용 (분석 시스템의 평가기 참조 없음).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from aiops_evaluation.domain.ground_truth import NON_CAUSE_LABELS, POLICY
from aiops_evaluation.domain.judgment import Decision, Judgment
from aiops_evaluation.domain.split import Split

UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True)
class LabelledEvent:
    judgment: Judgment
    label: str
    split: Split
    run_started_at: datetime


@dataclass(frozen=True)
class IncidentView:
    """판정 결과에서 재구성한 Incident. 원인 = 소속 Event 라벨 다수결(동률 시 가장 이른 Event 라벨)."""

    incident_id: str
    run_id: str
    run_started_at: datetime
    split: Split
    labels: Mapping[str, int]
    cause: str
    repeat_of: str | None
    error_code: str | None = None  # 첫 Event 오류 코드 (혼합 원인 분해용)

    @property
    def is_mixed(self) -> bool:
        return len(self.labels) > 1


def build_incidents(events: Iterable[LabelledEvent]) -> dict[str, IncidentView]:
    grouped: dict[str, list[LabelledEvent]] = defaultdict(list)
    for event in events:
        if event.judgment.incident_id:
            grouped[event.judgment.incident_id].append(event)
    incidents: dict[str, IncidentView] = {}
    for incident_id, members in grouped.items():
        members.sort(key=lambda e: (e.judgment.observed_at, e.judgment.event_id))
        labels = Counter(e.label for e in members)
        first_seen = {label: index for index, label in reversed(list(enumerate(e.label for e in members)))}
        first = members[0]
        repeat_of = next(
            (e.judgment.repeat_of for e in members if e.judgment.decision == Decision.REPEAT), None
        )
        incidents[incident_id] = IncidentView(
            incident_id=incident_id,
            run_id=first.judgment.run_id,
            run_started_at=first.run_started_at,
            split=first.split,
            labels=dict(labels),
            # 다수결, 동률 시 가장 이른 Event 라벨
            cause=max(labels, key=lambda label: (labels[label], -first_seen[label])),
            repeat_of=repeat_of,
            error_code=first.judgment.error_code,
        )
    return incidents


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


@dataclass(frozen=True)
class RepeatScore:
    true_positive: int
    false_positive: int
    false_negative: int
    precision: float | None
    recall: float | None
    unresolved_targets: int = 0
    links: Mapping[str, int] = field(default_factory=dict)
    by_cause: Mapping[str, Mapping[str, int]] = field(default_factory=dict)


def repeat_score(
    incidents: Mapping[str, IncidentView],
    scored: Sequence[IncidentView],
    cause_run_starts: Mapping[str, Sequence[datetime]],
) -> RepeatScore:
    """반복 판정 Precision·Recall (Incident 단위).

    - 예측 반복: REPEAT 판정으로 생성된 Incident (repeat_of 보유)
    - 정답 반복: 원인 라벨(POLICY·NOISE 제외) c의 Incident 중, 더 이른 시작의 유효 실행에 c 라벨 Event가 있는 경우
    - TP: 예측 반복 ∧ 원인 라벨 ∧ 연결 대상 Incident 원인 동일 ∧ 연결 대상 실행이 더 이름
    - 판정 파일에 없는 연결 대상: FP, 별도 건수(unresolved_targets)
    """
    tp = fp = fn = unresolved = 0
    links: Counter[str] = Counter()
    by_cause: dict[str, Counter[str]] = defaultdict(Counter)
    for incident in scored:
        target = incidents.get(incident.repeat_of) if incident.repeat_of else None
        actual = incident.cause not in NON_CAUSE_LABELS and any(
            start < incident.run_started_at for start in cause_run_starts.get(incident.cause, ())
        )
        correct = (
            target is not None
            and incident.cause not in NON_CAUSE_LABELS
            and target.cause == incident.cause
            and target.run_started_at < incident.run_started_at
        )
        if incident.repeat_of:
            unresolved += target is None
            links[f"{incident.cause}->{target.cause if target else UNRESOLVED}"] += 1
            if correct:
                tp += 1
                by_cause[incident.cause]["true_positive"] += 1
            else:
                fp += 1
                by_cause[incident.cause]["false_positive"] += 1
        if actual and not correct:
            fn += 1
            by_cause[incident.cause]["false_negative"] += 1
    return RepeatScore(
        true_positive=tp,
        false_positive=fp,
        false_negative=fn,
        precision=_ratio(tp, tp + fp),
        recall=_ratio(tp, tp + fn),
        unresolved_targets=unresolved,
        links=dict(sorted(links.items())),
        by_cause={cause: dict(counts) for cause, counts in sorted(by_cause.items())},
    )


@dataclass(frozen=True)
class FalseMergeScore:
    mixed: int
    total: int
    rate: float | None
    mixed_by_error_code: Mapping[str, int] = field(default_factory=dict)


def incident_false_merge(scored: Sequence[IncidentView]) -> FalseMergeScore:
    """Incident 내 서로 다른 정답 라벨 혼합 비율 = 라벨 2종 이상 Incident 수 / Incident 수.

    mixed_by_error_code: 혼합 Incident의 첫 Event 오류 코드별 개수 (코드 없음 = `-`).
    """
    mixed = [incident for incident in scored if incident.is_mixed]
    by_code = Counter(incident.error_code or "-" for incident in mixed)
    return FalseMergeScore(
        len(mixed), len(scored), _ratio(len(mixed), len(scored)), dict(sorted(by_code.items()))
    )


def issue_false_merge(
    incidents: Mapping[str, IncidentView], split_filter: set[Split], run_scope: Collection[str] | None = None
) -> FalseMergeScore:
    """반복 연결 묶음 기준 혼합 비율.

    묶음 = repeat_of 연결의 연결 요소. 대상 = Incident 2개 이상 묶음 중 분리 대상 Incident 포함 묶음.
    혼합 = 묶음 내 Incident 원인 2종 이상.
    """
    parent = {incident_id: incident_id for incident_id in incidents}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for incident in incidents.values():
        if incident.repeat_of in parent:
            parent[find(incident.incident_id)] = find(incident.repeat_of)
    groups: dict[str, list[IncidentView]] = defaultdict(list)
    for incident in incidents.values():
        groups[find(incident.incident_id)].append(incident)
    considered = [
        members
        for members in groups.values()
        if len(members) > 1
        and any(
            member.split in split_filter and (run_scope is None or member.run_id in run_scope)
            for member in members
        )
    ]
    mixed = sum(len({member.cause for member in members}) > 1 for members in considered)
    return FalseMergeScore(mixed, len(considered), _ratio(mixed, len(considered)))


@dataclass(frozen=True)
class CoverageScore:
    decided: int
    total: int
    rate: float | None
    deferred_decisions: Mapping[str, int] = field(default_factory=dict)


def coverage(events: Sequence[LabelledEvent]) -> CoverageScore:
    """판단 보류 없이 결정한 Event 비율. 결정 = NEW·REPEAT·ATTACHED·IGNORED, 그 밖의 값 = 보류."""
    decided = sum(event.judgment.is_decided for event in events)
    deferred = Counter(event.judgment.decision for event in events if not event.judgment.is_decided)
    return CoverageScore(decided, len(events), _ratio(decided, len(events)), dict(deferred))


@dataclass(frozen=True)
class PolicyScore:
    """정책 거절 구분: POLICY 라벨 Event의 IGNORED 비율, POLICY 아닌 Event의 IGNORED 수(장애 누락)."""

    policy_events: int
    policy_ignored: int
    policy_ignored_rate: float | None
    non_policy_ignored: int
    policy_cause_incidents: int


def policy_score(events: Sequence[LabelledEvent], scored: Sequence[IncidentView]) -> PolicyScore:
    policy = [event for event in events if event.label == POLICY]
    ignored = sum(event.judgment.decision == Decision.IGNORED for event in policy)
    non_policy_ignored = sum(
        event.label != POLICY and event.judgment.decision == Decision.IGNORED for event in events
    )
    return PolicyScore(
        policy_events=len(policy),
        policy_ignored=ignored,
        policy_ignored_rate=_ratio(ignored, len(policy)),
        non_policy_ignored=non_policy_ignored,
        policy_cause_incidents=sum(incident.cause == POLICY for incident in scored),
    )


def nearest_rank(values: Sequence[float], quantile: float) -> float | None:
    """백분위수(nearest-rank): 오름차순 정렬 값의 ceil(q × n)번째."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(quantile * len(ordered))) - 1]


@dataclass(frozen=True)
class ProcessingTime:
    count: int
    p50_ms: float | None
    p95_ms: float | None
    max_ms: float | None


def processing_time(events: Sequence[LabelledEvent]) -> ProcessingTime:
    values = [event.judgment.processing_ms for event in events]
    return ProcessingTime(
        count=len(values),
        p50_ms=nearest_rank(values, 0.50),
        p95_ms=nearest_rank(values, 0.95),
        max_ms=max(values) if values else None,
    )


def total_llm_tokens(events: Sequence[LabelledEvent]) -> int:
    return sum(event.judgment.llm_tokens for event in events)
