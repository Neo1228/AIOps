"""판정 결과 + 정답 → 평가 보고 (docs/guides/evaluation.md).

- 정답 라벨 부여 대상: 정답 파일이 있고 유효한(완료 + 해제 확인) 실행의 Event
- 제외 실행: 정답 디렉터리의 무효 실행 전부(판정 Event 유무·분리 무관) + 정답 없는 판정 실행
- 이력 기준(정답 반복 여부, 연결 대상 원인): 분리와 무관한 전체 유효 실행
- 채점 대상: 선택한 분리(train·eval·all)에 속한 실행의 Event와 Incident
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from aiops_evaluation.domain.ground_truth import NON_CAUSE_LABELS, RunTruth
from aiops_evaluation.domain.judgment import Judgment, JudgmentError
from aiops_evaluation.domain.metrics import (
    CoverageScore,
    FalseMergeScore,
    LabelledEvent,
    PolicyScore,
    ProcessingTime,
    RepeatScore,
    build_incidents,
    coverage,
    incident_false_merge,
    issue_false_merge,
    policy_score,
    processing_time,
    repeat_score,
    total_llm_tokens,
)
from aiops_evaluation.domain.split import Split, SplitSelection, split_of

NO_GROUND_TRUTH = "no ground truth"


@dataclass(frozen=True)
class RunSummary:
    run_id: str
    scenario_id: str
    condition: str
    split: Split
    events: int


@dataclass(frozen=True)
class EvaluationReport:
    method: str | None
    split: SplitSelection
    # 적용 유예(초): --grace-seconds 지정값, 생략 시 정답 실행의 실행별 유예(전부 같을 때 그 값, 상이·정답 0건이면 None)
    label_grace_seconds: float | None
    scored_runs: tuple[RunSummary, ...]
    excluded_runs: Mapping[str, str]
    runs_without_events: tuple[str, ...]
    events_by_label: Mapping[str, int]
    excluded_events: int
    incidents: int
    repeat: RepeatScore
    false_merge: FalseMergeScore
    issue_false_merge: FalseMergeScore
    coverage: CoverageScore
    policy: PolicyScore
    processing_time: ProcessingTime
    llm_tokens: int
    conditions: Mapping[str, Mapping[str, int]] = field(default_factory=dict)


def evaluate(
    judgments: Iterable[Judgment],
    truths: Mapping[str, RunTruth],
    selection: SplitSelection = SplitSelection.ALL,
    grace_seconds: float | None = None,
    unusable_runs: Mapping[str, str] | None = None,
    run_scope: Collection[str] | None = None,
) -> EvaluationReport:
    """run_scope: 채점 대상 실행 제한(예: 규칙 설계 이후 실행만). 반복 연결 대상·정답 반복 판단은 전체 실행 기준 유지."""
    items = list(judgments)
    methods = {judgment.method for judgment in items}
    if len(methods) > 1:
        raise JudgmentError(f"judgments mix methods {sorted(methods)}; evaluate one method at a time")

    excluded: dict[str, str] = {}
    labelled: list[LabelledEvent] = []
    for judgment in items:
        truth = truths.get(judgment.run_id)
        if truth is None:
            excluded[judgment.run_id] = (unusable_runs or {}).get(judgment.run_id, NO_GROUND_TRUTH)
            continue
        reason = truth.invalid_reason()
        if reason is not None:
            excluded[judgment.run_id] = reason
            continue
        labelled.append(
            LabelledEvent(
                judgment=judgment,
                label=truth.label_at(judgment.observed_at, grace_seconds),
                split=split_of(truth.condition_key()),
                run_started_at=truth.started_at,
            )
        )

    for run_id, truth in truths.items():  # 판정 Event 없는 무효 실행도 사유 표시
        reason = truth.invalid_reason()
        if reason is not None:
            excluded.setdefault(run_id, reason)
    for run_id, reason in (unusable_runs or {}).items():
        excluded.setdefault(run_id, reason)

    incidents = build_incidents(labelled)
    splits = {split for split in Split if selection.includes(split)}

    def in_scope(split: Split, run_id: str) -> bool:
        return split in splits and (run_scope is None or run_id in run_scope)

    scored_events = [event for event in labelled if in_scope(event.split, event.judgment.run_id)]
    scored_incidents = sorted(
        (incident for incident in incidents.values() if in_scope(incident.split, incident.run_id)),
        key=lambda incident: (incident.run_started_at, incident.incident_id),
    )

    cause_run_starts: dict[str, set[datetime]] = defaultdict(set)
    for event in labelled:
        if event.label not in NON_CAUSE_LABELS:
            cause_run_starts[event.label].add(event.run_started_at)

    events_per_run = Counter(event.judgment.run_id for event in scored_events)
    scored_runs = tuple(
        RunSummary(
            run_id=run_id,
            scenario_id=truths[run_id].scenario_id,
            condition=truths[run_id].condition_key(),
            split=split_of(truths[run_id].condition_key()),
            events=events_per_run[run_id],
        )
        for run_id in sorted(events_per_run, key=lambda run_id: truths[run_id].started_at)
    )
    present = {event.judgment.run_id for event in labelled}
    runs_without_events = tuple(
        sorted(
            run_id
            for run_id, truth in truths.items()
            if run_id not in present
            and truth.invalid_reason() is None
            and in_scope(split_of(truth.condition_key()), run_id)
        )
    )
    conditions: dict[str, Counter[str]] = defaultdict(Counter)
    for summary in scored_runs:
        conditions[summary.condition]["runs_with_events"] += 1
    for run_id in runs_without_events:
        conditions[truths[run_id].condition_key()]["runs_without_events"] += 1

    return EvaluationReport(
        method=next(iter(methods), None),
        split=selection,
        label_grace_seconds=_applied_grace(truths, grace_seconds),
        scored_runs=scored_runs,
        excluded_runs=dict(sorted(excluded.items())),
        runs_without_events=runs_without_events,
        events_by_label=dict(sorted(Counter(event.label for event in scored_events).items())),
        excluded_events=len(items) - len(labelled),
        incidents=len(scored_incidents),
        repeat=repeat_score(
            incidents, scored_incidents, {cause: sorted(starts) for cause, starts in cause_run_starts.items()}
        ),
        false_merge=incident_false_merge(scored_incidents),
        issue_false_merge=issue_false_merge(incidents, splits, run_scope),
        coverage=coverage(scored_events),
        policy=policy_score(scored_events, scored_incidents),
        processing_time=processing_time(scored_events),
        llm_tokens=total_llm_tokens(scored_events),
        conditions={key: dict(counts) for key, counts in sorted(conditions.items())},
    )


def _applied_grace(truths: Mapping[str, RunTruth], grace_seconds: float | None) -> float | None:
    if grace_seconds is not None:
        return grace_seconds
    values = {truth.label_grace_seconds for truth in truths.values()}
    return values.pop() if len(values) == 1 else None
