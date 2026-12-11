"""근본 원인 서비스 순위 + 정답 → 방식별·분리별·시스템별·결함별 보고 (EXP-0114).

- 채점 대상 = 정답이 있는 사례의 예측. 정답 없는 사례의 예측은 `unlabelled_cases`에 건수만 보고
- 같은 (방식, 모드)가 한 사례에 2건 이상이면 입력 오류
- 분리 선택(train·eval·all)은 정답 TSV의 `split` 열 기준
- 지연 분위수 p50·p95·p99는 nearest-rank (evaluation.md §3.2와 같은 정의)
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from aiops_evaluation.domain.rca_ranking import (
    RcaLabel,
    RcaPrediction,
    RcaRankingError,
    paired_difference,
    rank_of,
    wilson,
)
from aiops_evaluation.domain.split import SplitSelection

GROUPINGS: Mapping[str, Callable[[RcaLabel], str]] = {
    "split": lambda label: label.split,
    "suite": lambda label: label.suite,
    "system": lambda label: label.system,
    "fault": lambda label: label.fault,
    "suite_system": lambda label: f"{label.suite}-{label.system}",
}


def nearest_rank(values: Sequence[float], percentile: float) -> float | None:
    """오름차순 ceil(p/100 × n)번째."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile / 100 * len(ordered)))
    return round(ordered[min(len(ordered), rank) - 1], 3)


@dataclass(frozen=True)
class RcaScore:
    cases: int
    answered: int
    coverage: float | None
    top1: dict[str, object]
    top3: dict[str, object]
    top5: dict[str, object]
    avg5: float | None
    mrr: float | None
    selective_top1: float | None


def score(ranks: Sequence[int | None], answered: Sequence[bool]) -> RcaScore:
    total = len(ranks)
    if total == 0:
        return RcaScore(0, 0, None, {}, {}, {}, None, None, None)

    def hits(k: int) -> int:
        return sum(1 for rank in ranks if rank is not None and rank <= k)

    def proportion(k: int) -> dict[str, object]:
        p = wilson(hits(k), total)
        return {"hits": p.hits, "rate": p.rate, "ci95": [p.low, p.high]}

    answered_count = sum(answered)
    answered_hits = sum(1 for rank, was in zip(ranks, answered, strict=True) if was and rank == 1)
    return RcaScore(
        cases=total,
        answered=answered_count,
        coverage=round(answered_count / total, 4),
        top1=proportion(1),
        top3=proportion(3),
        top5=proportion(5),
        avg5=round(sum(hits(k) for k in range(1, 6)) / (5 * total), 4),
        mrr=round(sum(1 / rank for rank in ranks if rank is not None) / total, 4),
        selective_top1=round(answered_hits / answered_count, 4) if answered_count else None,
    )


def evaluate_rca(
    predictions: Iterable[RcaPrediction],
    labels: Mapping[str, RcaLabel],
    selection: SplitSelection = SplitSelection.ALL,
    reference: str | None = None,
) -> dict[str, object]:
    by_method: dict[str, dict[str, RcaPrediction]] = defaultdict(dict)
    unlabelled = 0
    for prediction in predictions:
        if prediction.case_id not in labels:
            unlabelled += 1
            continue
        key = f"{prediction.method}@{prediction.mode}"
        if prediction.case_id in by_method[key]:
            raise RcaRankingError(f"duplicate prediction {key} {prediction.case_id}")
        by_method[key][prediction.case_id] = prediction
    chosen = {cid for cid, label in labels.items() if selection.value in ("all", label.split)}
    report: dict[str, object] = {"split": selection.value, "unlabelled_cases": unlabelled, "methods": {}}
    ranks_by_method: dict[str, dict[str, int | None]] = {}
    for key, predicted in sorted(by_method.items()):
        scored_ids = sorted(cid for cid in predicted if cid in chosen)
        ranks = {cid: rank_of(predicted[cid], labels[cid]) for cid in scored_ids}
        ranks_by_method[key] = ranks
        answered = {cid: not predicted[cid].abstained for cid in scored_ids}
        entry: dict[str, object] = {"overall": score(list(ranks.values()), list(answered.values())).__dict__}
        for name, grouper in GROUPINGS.items():
            groups: dict[str, list[str]] = defaultdict(list)
            for cid in scored_ids:
                groups[grouper(labels[cid])].append(cid)
            entry[f"by_{name}"] = {
                group: score([ranks[c] for c in ids], [answered[c] for c in ids]).__dict__
                for group, ids in sorted(groups.items())
            }
        totals = [p.total_ms for p in (predicted[cid] for cid in scored_ids) if p.total_ms is not None]
        cpu = [p.cpu_ms for p in (predicted[cid] for cid in scored_ids) if p.cpu_ms is not None]
        entry["latency_ms"] = {
            "p50": nearest_rank(totals, 50),
            "p95": nearest_rank(totals, 95),
            "p99": nearest_rank(totals, 99),
            "mean": round(sum(totals) / len(totals), 3) if totals else None,
        }
        entry["cpu_ms_mean"] = round(sum(cpu) / len(cpu), 3) if cpu else None
        report["methods"][key] = entry  # type: ignore[index]
    if reference is not None and reference in ranks_by_method:
        paired: dict[str, object] = {}
        for key, ranks in ranks_by_method.items():
            if key == reference:
                continue
            shared = sorted(set(ranks) & set(ranks_by_method[reference]))
            result = {
                f"top{k}": paired_difference(
                    [ranks[c] for c in shared], [ranks_by_method[reference][c] for c in shared], k
                )
                for k in (1, 3)
            }
            paired[key] = {"cases": len(shared), "difference_vs_reference_mean_low_high": result}
        report["paired"] = {"reference": reference, "methods": paired}
    return report
