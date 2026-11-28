"""변경 후보 순위 (공유 계약 change-ranking-export.v1: 한 줄 = Incident 1건)와 원인 변경 순위 판정."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

TOP_K = (1, 3)


class ChangeRankingError(ValueError):
    pass


@dataclass(frozen=True)
class RankedChange:
    rank: int
    key: str
    version: int | None
    changed_at: datetime


@dataclass(frozen=True)
class IncidentChangeRanking:
    run_id: str
    incident_id: str
    method: str
    incident_started_at: datetime
    window_seconds: float
    candidates: tuple[RankedChange, ...]
    processing_ms: float

    def __post_init__(self) -> None:
        ranks = [candidate.rank for candidate in self.candidates]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ChangeRankingError(f"{self.incident_id}: ranks must be 1..N in order, got {ranks}")
        if self.processing_ms < 0:
            raise ChangeRankingError(f"{self.incident_id}: processing_ms must be >= 0")
