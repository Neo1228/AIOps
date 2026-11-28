"""분석 결과 내보내기 1줄 = 오류 Event 1건의 판정 (Phase 1 공유 계약: 내보내기 JSONL)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Decision(StrEnum):
    """결정 판정 값. 그 밖의 값(계약의 DEFERRED 포함)은 판단 보류로 집계 (Coverage)."""

    NEW = "NEW"
    REPEAT = "REPEAT"
    ATTACHED = "ATTACHED"
    IGNORED = "IGNORED"


DECIDED = frozenset(Decision)


class JudgmentError(ValueError):
    pass


@dataclass(frozen=True)
class Judgment:
    event_id: str
    run_id: str
    source: str
    observed_at: datetime
    service: str
    error_code: str | None
    category: str | None
    method: str
    fingerprint: str
    incident_id: str | None
    decision: str
    repeat_of: str | None
    processing_ms: float
    llm_tokens: int

    def __post_init__(self) -> None:
        if not self.event_id or not self.run_id:
            raise JudgmentError("event_id and run_id required")
        if self.observed_at.tzinfo is None:
            raise JudgmentError(f"observed_at must carry a timezone: {self.event_id}")
        if self.processing_ms < 0:
            raise JudgmentError(f"processing_ms must be >= 0: {self.event_id}")
        if self.llm_tokens < 0:
            raise JudgmentError(f"llm_tokens must be >= 0: {self.event_id}")
        if self.decision == Decision.REPEAT and not self.repeat_of:
            raise JudgmentError(f"REPEAT requires repeat_of: {self.event_id}")
        if self.decision in (Decision.NEW, Decision.REPEAT, Decision.ATTACHED) and not self.incident_id:
            raise JudgmentError(f"{self.decision} requires incident_id: {self.event_id}")

    @property
    def is_decided(self) -> bool:
        return self.decision in DECIDED
