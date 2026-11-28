"""변경 후보 순위 + 정답 → 변경 추적 평가 보고 (docs/guides/evaluation.md §6, Phase 3 P3-03·P3-04).

- 채점 대상 Incident: 정답 파일이 유효하고(완료 + 해제 확인) 원인 변경이 기록된 실행, 선택 분리(train·eval·all) 소속,
  Incident 시작 ∈ [원인 변경 시각, remove 시작 + 유예). 원인 변경 전 시작 Incident는 그 변경의 결과일 수 없어 제외
- Top-k Accuracy = 원인 변경이 후보 순위 k위 이내인 Incident 비율. 후보 구간 밖(미포함)은 실패
- 실행 단위 보조 지표: 채점 대상 Incident 중 가장 이른 Incident의 Top-k (실행마다 1건, Incident 분할 수의 영향 제거)
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from aiops_evaluation.domain.change_ranking import TOP_K, ChangeRankingError, IncidentChangeRanking
from aiops_evaluation.domain.ground_truth import RunTruth
from aiops_evaluation.domain.split import SplitSelection, split_of

NO_GROUND_TRUTH = "no ground truth"
NO_CAUSAL_CHANGE = "no causal change"
OUTSIDE_SPLIT = "outside split"
BEFORE_CAUSAL_CHANGE = "started before causal change"
AFTER_FAULT_INTERVAL = "started after fault interval"
ABSENT = "absent"


@dataclass(frozen=True)
class TopKScore:
    k: int
    hits: int
    total: int
    accuracy: float | None


@dataclass(frozen=True)
class ScoredIncident:
    run_id: str
    incident_id: str
    condition: str
    cause_rank: int | None  # None = 후보 미포함
    candidates: int


@dataclass(frozen=True)
class ChangeRankingReport:
    method: str | None
    split: SplitSelection
    window_seconds: float | None  # 줄마다 같으면 그 값, 상이하면 None
    grace_seconds: float | None
    scored_runs: tuple[str, ...]
    runs_without_scored_incident: tuple[str, ...]
    excluded_runs: Mapping[str, str]
    unscored_incidents: Mapping[str, int]
    incidents: int
    top_k: tuple[TopKScore, ...]
    run_top_k: tuple[TopKScore, ...]
    cause_ranks: Mapping[str, int]
    mean_candidates: float | None
    processing_ms_mean: float | None
    scored: tuple[ScoredIncident, ...] = field(default_factory=tuple)


def _top_k(ranks: list[int | None]) -> tuple[TopKScore, ...]:
    scores = []
    for k in TOP_K:
        hits = sum(1 for rank in ranks if rank is not None and rank <= k)
        scores.append(TopKScore(k, hits, len(ranks), round(hits / len(ranks), 4) if ranks else None))
    return tuple(scores)


def _cause_rank(ranking: IncidentChangeRanking, truth: RunTruth) -> int | None:
    assert truth.causal_change is not None
    for candidate in ranking.candidates:
        if truth.causal_change.matches(candidate.key, candidate.version, candidate.changed_at):
            return candidate.rank
    return None


def evaluate_change_rankings(
    rankings: Iterable[IncidentChangeRanking],
    truths: Mapping[str, RunTruth],
    selection: SplitSelection = SplitSelection.ALL,
    grace_seconds: float | None = None,
    unusable_runs: Mapping[str, str] | None = None,
) -> ChangeRankingReport:
    """grace_seconds: 실행별 유예(정답 파일 부하 응답 대기 상한) 대신 쓸 값. None이면 실행별 유예."""
    items = list(rankings)
    methods = {ranking.method for ranking in items}
    if len(methods) > 1:
        raise ChangeRankingError(f"rankings mix methods {sorted(methods)}; evaluate one method at a time")
    excluded: dict[str, str] = {}
    unscored: Counter[str] = Counter()
    scored: list[tuple[IncidentChangeRanking, ScoredIncident]] = []
    for ranking in items:
        truth = truths.get(ranking.run_id)
        if truth is None:
            excluded[ranking.run_id] = (unusable_runs or {}).get(ranking.run_id, NO_GROUND_TRUTH)
            unscored[excluded[ranking.run_id]] += 1
            continue
        if (reason := truth.invalid_reason()) is not None:
            excluded[ranking.run_id] = reason
            unscored[reason] += 1
            continue
        condition = truth.condition_key()
        if not selection.includes(split_of(condition)):
            unscored[OUTSIDE_SPLIT] += 1
            continue
        if truth.causal_change is None:
            unscored[NO_CAUSAL_CHANGE] += 1
            continue
        grace = truth.label_grace_seconds if grace_seconds is None else grace_seconds
        if ranking.incident_started_at < truth.causal_change.changed_at:
            unscored[BEFORE_CAUSAL_CHANGE] += 1
            continue
        if ranking.incident_started_at >= truth.remove_started_at + timedelta(seconds=grace):
            unscored[AFTER_FAULT_INTERVAL] += 1
            continue
        incident = ScoredIncident(
            ranking.run_id,
            ranking.incident_id,
            condition,
            _cause_rank(ranking, truth),
            len(ranking.candidates),
        )
        scored.append((ranking, incident))

    expected_runs = sorted(
        run_id
        for run_id, truth in truths.items()
        if truth.causal_change is not None
        and truth.invalid_reason() is None
        and selection.includes(split_of(truth.condition_key()))
    )
    scored_runs = sorted({incident.run_id for _, incident in scored})
    first_by_run: dict[str, tuple[IncidentChangeRanking, ScoredIncident]] = {}
    for ranking, incident in scored:
        current = first_by_run.get(incident.run_id)
        if current is None or ranking.incident_started_at < current[0].incident_started_at:
            first_by_run[incident.run_id] = (ranking, incident)
    ranks = [incident.cause_rank for _, incident in scored]
    rank_counts: dict[str, int] = defaultdict(int)
    for rank in ranks:
        rank_counts[str(rank) if rank is not None else ABSENT] += 1
    windows = {ranking.window_seconds for ranking, _ in scored} or {r.window_seconds for r in items}
    return ChangeRankingReport(
        method=next(iter(methods), None),
        split=selection,
        window_seconds=next(iter(windows)) if len(windows) == 1 else None,
        grace_seconds=grace_seconds,
        scored_runs=tuple(scored_runs),
        runs_without_scored_incident=tuple(run for run in expected_runs if run not in first_by_run),
        excluded_runs=dict(sorted(excluded.items())),
        unscored_incidents=dict(sorted(unscored.items())),
        incidents=len(scored),
        top_k=_top_k(ranks),
        run_top_k=_top_k([incident.cause_rank for _, incident in first_by_run.values()]),
        cause_ranks=dict(sorted(rank_counts.items())),
        mean_candidates=round(sum(i.candidates for _, i in scored) / len(scored), 3) if scored else None,
        processing_ms_mean=round(sum(r.processing_ms for r, _ in scored) / len(scored), 3)
        if scored
        else None,
        scored=tuple(incident for _, incident in scored),
    )
