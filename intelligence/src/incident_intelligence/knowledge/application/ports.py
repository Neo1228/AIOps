"""knowledge 포트: 지식 저장소, Investigation Context 원본.

Investigation 기록 조회: investigation 포트 `InvestigationRepository`의 읽기 메서드만 사용.
"""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeReview,
    KnowledgeStatus,
    SourceInvestigation,
)


class IncidentContextSource(Protocol):
    """a7 Incident → Investigation Context (구현: investigation `BuildContext`)."""

    def build(self, incident_id: UUID) -> InvestigationContext: ...


class KnowledgeRepository(Protocol):
    def versions(self, kind: KnowledgeKind, key: str) -> list[KnowledgeEntry]:
        """같은 (종류, 키)의 전체 버전, 버전 내림차순."""
        ...

    def add(self, item: KnowledgeEntry) -> None:
        """새 버전 저장 (출처 포함). (종류, 키, 버전) 중복 시 오류."""
        ...

    def add_source(self, knowledge_id: UUID, source: SourceInvestigation) -> bool:
        """출처 추가. 이미 있으면 False."""
        ...

    def get(self, knowledge_id: UUID) -> KnowledgeEntry | None: ...

    def list_items(
        self, status: KnowledgeStatus | None = None, kind: KnowledgeKind | None = None
    ) -> list[KnowledgeEntry]:
        """종류·키·버전 순."""
        ...

    def review(self, review: KnowledgeReview) -> bool:
        """조건부 전이(현재 상태 = review.from_status, 버전 일치) + 검토 기록. 실패(선행 검토) = False."""
        ...

    def list_reviews(self, knowledge_id: UUID) -> list[KnowledgeReview]: ...

    def find_similar(
        self, signature: IncidentSignature, kinds: Sequence[KnowledgeKind], limit_per_kind: int
    ) -> list[tuple[KnowledgeEntry, float]]:
        """(종류, 키)별 최신 APPROVED 버전 중 서명 유사 항목 (`similarity` 규칙), 종류별 상위 N, 유사도 내림차순."""
        ...
