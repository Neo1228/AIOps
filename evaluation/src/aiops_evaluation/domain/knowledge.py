"""운영 지식 후보 (공유 계약 knowledge-export.v1)와 검토 결정 (knowledge-review.v1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

KINDS = frozenset({"EPISODE", "STRATEGY", "REFUTATION"})
STATUSES = frozenset({"CANDIDATE", "APPROVED", "REJECTED"})


class KnowledgeError(ValueError):
    pass


@dataclass(frozen=True)
class CandidateSource:
    run_id: str
    incident_started_at: datetime
    root_cause_service: str | None


@dataclass(frozen=True)
class KnowledgeCandidate:
    knowledge_id: str
    kind: str
    version: int
    status: str
    claim_service: str | None
    sources: tuple[CandidateSource, ...]

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise KnowledgeError(f"{self.knowledge_id}: unknown kind {self.kind!r}")
        if self.status not in STATUSES:
            raise KnowledgeError(f"{self.knowledge_id}: unknown status {self.status!r}")
        if self.version < 1:
            raise KnowledgeError(f"{self.knowledge_id}: version must be >= 1")
        if (self.kind == "STRATEGY") != (self.claim_service is None):
            raise KnowledgeError(f"{self.knowledge_id}: claim_service must be null exactly for STRATEGY")
        if not self.sources:
            raise KnowledgeError(f"{self.knowledge_id}: sources must not be empty")


@dataclass(frozen=True)
class ReviewDecision:
    knowledge_id: str
    version: int
    outcome: str  # APPROVED | REJECTED
    reviewer: str
    reason: str

    def to_record(self) -> dict[str, object]:
        """knowledge-review.v1 한 줄 (필드 순서 = 계약 순서)."""
        return {
            "knowledge_id": self.knowledge_id,
            "version": self.version,
            "outcome": self.outcome,
            "reviewer": self.reviewer,
            "reason": self.reason,
        }
