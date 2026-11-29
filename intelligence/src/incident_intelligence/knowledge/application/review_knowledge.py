"""지식 승인·기각 (P6-01, PROJECT.md §8.3 2·6단계: 담당자 검토 → 검증 통과 지식만 활성).

검토 입력 두 가지, 같은 유스케이스·같은 기록(`knowledge_review`):
- 담당자: `knowledge review <knowledge_id> --outcome approved|rejected --reason …`
- 검토 결정 파일: `knowledge review --decisions <jsonl>` (계약 `contracts/events/knowledge-review.v1.schema.json`).
  Phase 6 측정의 검토 대역은 평가기가 학습 분리(train) 실행 Investigation만 대조해 만든 결정 파일 → 분석 코드는 결정
  (승인·기각·사유)만 읽고 정답 데이터 미참조 (R4)
- 버전 확인: 결정의 version ≠ 저장 버전이면 거부 (검토 뒤 바뀐 후보에 옛 결정 적용 차단)
"""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from incident_intelligence.knowledge.application.ports import KnowledgeRepository
from incident_intelligence.knowledge.domain.knowledge import (
    InvalidReviewError,
    KnowledgeEntry,
    KnowledgeReview,
    KnowledgeStatus,
)

OUTCOMES = {"approved": KnowledgeStatus.APPROVED, "rejected": KnowledgeStatus.REJECTED}


class KnowledgeNotFoundError(ValueError):
    pass


class StaleDecisionError(InvalidReviewError):
    """결정 버전 ≠ 저장 버전."""


@dataclass(frozen=True)
class ReviewDecision:
    knowledge_id: UUID
    version: int
    outcome: KnowledgeStatus
    reviewer: str
    reason: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ReviewDecision":
        outcome = KnowledgeStatus(str(data["outcome"]))
        if outcome is KnowledgeStatus.CANDIDATE:
            raise ValueError("outcome은 APPROVED·REJECTED")
        return cls(
            UUID(str(data["knowledge_id"])),
            int(data["version"]),
            outcome,
            str(data["reviewer"]),
            str(data["reason"]),
        )


@dataclass
class ReviewBatchResult:
    applied: Counter[str] = field(default_factory=Counter)  # 결과 상태별
    refused: Counter[str] = field(default_factory=Counter)  # 거부 사유별

    def to_dict(self) -> dict[str, object]:
        return {"applied": dict(sorted(self.applied.items())), "refused": dict(sorted(self.refused.items()))}


class ReviewKnowledge:
    def __init__(
        self, repository: KnowledgeRepository, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._repository = repository
        self._clock = clock

    def execute(
        self,
        knowledge_id: UUID,
        outcome: KnowledgeStatus,
        reviewer: str,
        reason: str,
        version: int | None = None,
    ) -> KnowledgeEntry:
        item = self._repository.get(knowledge_id)
        if item is None:
            raise KnowledgeNotFoundError(f"지식 없음: {knowledge_id}")
        if version is not None and version != item.version:
            raise StaleDecisionError(f"{knowledge_id}: 결정 버전 {version} ≠ 저장 버전 {item.version}")
        now = self._clock()
        reviewed = item.reviewed(outcome, now)
        review = KnowledgeReview(knowledge_id, item.version, item.status, outcome, reviewer, reason, now)
        if not self._repository.review(review):
            raise InvalidReviewError(f"{knowledge_id}: 다른 검토가 먼저 반영됨")
        return reviewed

    def apply(self, decisions: Iterable[ReviewDecision]) -> ReviewBatchResult:
        """결정 파일 일괄 적용. 거부(없음·버전 불일치·전이 불가)는 사유별 집계 후 계속."""
        result = ReviewBatchResult()
        for decision in decisions:
            try:
                item = self.execute(
                    decision.knowledge_id,
                    decision.outcome,
                    decision.reviewer,
                    decision.reason,
                    decision.version,
                )
            except KnowledgeNotFoundError:
                result.refused["not_found"] += 1
            except StaleDecisionError:
                result.refused["version_mismatch"] += 1
            except InvalidReviewError:
                result.refused["invalid_transition"] += 1
            else:
                result.applied[item.status.value] += 1
        return result
