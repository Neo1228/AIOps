"""외부 데이터셋 근본 원인 서비스 순위 채점 (EXP-0114). 정답 = 사례별 근본 원인 서비스 1개, 예측 = 서비스 순위.

지표 (RCAEval 정의와 같음, WWW'25 §4.2): AC@k = 정답이 상위 k위 안에 든 사례 비율(정답 집합 크기 1이라 hit 여부),
Avg@5 = AC@1..AC@5 평균. 보조: Top-1·Top-3, MRR(순위 목록 밖 정답 = 0), Coverage = 보류하지 않은 사례 비율,
선택 정확도 = 보류하지 않은 사례 안의 Top-1. 보류(abstained) 사례는 정답 없음으로 계산(분모는 전체 사례).
신뢰구간: Wilson 95%(비율), 방식 간 차이는 사례 쌍 부트스트랩(시드 고정).
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

TOP_KS = (1, 3, 5)
BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20261212
Z_95 = 1.959963984540054


class RcaRankingError(ValueError):
    pass


@dataclass(frozen=True)
class RcaLabel:
    case_id: str
    suite: str
    system: str
    fault: str
    root_cause_service: str
    repetition: int
    split: str


@dataclass(frozen=True)
class RcaPrediction:
    case_id: str
    method: str
    mode: str
    ranking: tuple[str, ...]
    abstained: bool
    total_ms: float | None = None
    cpu_ms: float | None = None


@dataclass(frozen=True)
class Proportion:
    hits: int
    total: int
    rate: float | None
    low: float | None
    high: float | None


def wilson(hits: int, total: int) -> Proportion:
    if total == 0:
        return Proportion(0, 0, None, None, None)
    p = hits / total
    denominator = 1 + Z_95**2 / total
    center = (p + Z_95**2 / (2 * total)) / denominator
    margin = Z_95 * math.sqrt(p * (1 - p) / total + Z_95**2 / (4 * total**2)) / denominator
    return Proportion(
        hits, total, round(p, 4), round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)
    )


def rank_of(prediction: RcaPrediction, label: RcaLabel) -> int | None:
    """정답 서비스의 1부터 시작하는 순위. 보류·목록 밖 = None."""
    if prediction.abstained:
        return None
    try:
        return prediction.ranking.index(label.root_cause_service) + 1
    except ValueError:
        return None


def paired_difference(
    first: Sequence[int | None], second: Sequence[int | None], k: int = 1
) -> tuple[float, float, float] | None:
    """같은 사례 순서의 두 방식 AC@k 차이(first − second)와 사례 쌍 부트스트랩 95% 구간."""
    if len(first) != len(second) or not first:
        return None
    hits = [
        (int(a is not None and a <= k) - int(b is not None and b <= k))
        for a, b in zip(first, second, strict=True)
    ]
    rng = random.Random(BOOTSTRAP_SEED)
    means = sorted(sum(rng.choices(hits, k=len(hits))) / len(hits) for _ in range(BOOTSTRAP_RESAMPLES))
    low = means[int(0.025 * BOOTSTRAP_RESAMPLES)]
    high = means[int(0.975 * BOOTSTRAP_RESAMPLES) - 1]
    return round(sum(hits) / len(hits), 4), round(low, 4), round(high, 4)
