"""오류 Event 1건의 반복 판정 (PROJECT.md §5 처리 방식 표)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod


class Decision(StrEnum):
    NEW = "NEW"  # 같은 지문의 과거·진행 중 Incident 부재 → 새 Incident
    REPEAT = "REPEAT"  # 종료된 과거 Incident와 같은 지문 → 새 Incident + 과거 연결
    ATTACHED = "ATTACHED"  # 진행 중 Incident와 같은 지문 → 기존 Incident에 연관
    IGNORED = "IGNORED"  # 정책 거절: 분석 대상 아님, Incident 미생성

    @property
    def is_reviewable(self) -> bool:
        """담당자 검토 대상: 새 Incident를 만든 판정."""
        return self in (Decision.NEW, Decision.REPEAT)


@dataclass(frozen=True)
class Judgment:
    judgment_id: UUID
    event_id: UUID
    method: FingerprintMethod
    fingerprint: str
    decision: Decision
    incident_id: UUID | None
    repeat_of: UUID | None
    processing_ms: float
    judged_at: datetime
    llm_tokens: int = 0

    def __post_init__(self) -> None:
        if self.processing_ms < 0:
            raise ValueError("processing_ms는 0 이상")
        if self.llm_tokens < 0:
            raise ValueError("llm_tokens는 0 이상")
        if (self.decision is Decision.IGNORED) != (self.incident_id is None):
            raise ValueError("IGNORED만 incident_id 없음")
        if (self.decision is Decision.REPEAT) != (self.repeat_of is not None):
            raise ValueError("REPEAT만 repeat_of 보유")
