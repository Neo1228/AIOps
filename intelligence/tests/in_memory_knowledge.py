"""knowledge 테스트 대역: 메모리 지식 저장소 (PostgreSQL 저장소와 같은 규칙: 조건부 검토 전이, 최신 APPROVED 버전 조회,
도메인 `similarity` 유사도)."""

from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeReview,
    KnowledgeStatus,
    SourceInvestigation,
    similarity,
)


class InMemoryKnowledgeRepository:
    def __init__(self) -> None:
        self.items: dict[UUID, KnowledgeEntry] = {}
        self.reviews: list[KnowledgeReview] = []

    def versions(self, kind: KnowledgeKind, key: str) -> list[KnowledgeEntry]:
        found = [item for item in self.items.values() if item.kind is kind and item.key == key]
        return sorted(found, key=lambda item: -item.version)

    def add(self, item: KnowledgeEntry) -> None:
        if any(v.version == item.version for v in self.versions(item.kind, item.key)):
            raise AssertionError("duplicate (kind, key, version)")
        self.items[item.knowledge_id] = item

    def add_source(self, knowledge_id: UUID, source: SourceInvestigation) -> bool:
        item = self.items[knowledge_id]
        if any(s.investigation_id == source.investigation_id for s in item.sources):
            return False
        self.items[knowledge_id] = replace(item, sources=(*item.sources, source))
        return True

    def get(self, knowledge_id: UUID) -> KnowledgeEntry | None:
        return self.items.get(knowledge_id)

    def list_items(
        self, status: KnowledgeStatus | None = None, kind: KnowledgeKind | None = None
    ) -> list[KnowledgeEntry]:
        found = [
            item
            for item in self.items.values()
            if (status is None or item.status is status) and (kind is None or item.kind is kind)
        ]
        return sorted(found, key=lambda item: (item.kind.value, item.key, item.version))

    def review(self, review: KnowledgeReview) -> bool:
        item = self.items.get(review.knowledge_id)
        if item is None or item.status is not review.from_status or item.version != review.version:
            return False
        self.items[item.knowledge_id] = replace(item, status=review.to_status, updated_at=review.reviewed_at)
        self.reviews.append(review)
        return True

    def list_reviews(self, knowledge_id: UUID) -> list[KnowledgeReview]:
        return [review for review in self.reviews if review.knowledge_id == knowledge_id]

    def find_similar(
        self, signature: IncidentSignature, kinds: Sequence[KnowledgeKind], limit_per_kind: int
    ) -> list[tuple[KnowledgeEntry, float]]:
        latest: dict[tuple[KnowledgeKind, str], KnowledgeEntry] = {}
        for item in self.items.values():
            if item.status is KnowledgeStatus.APPROVED and item.kind in kinds:
                current = latest.get((item.kind, item.key))
                if current is None or item.version > current.version:
                    latest[(item.kind, item.key)] = item
        found: list[tuple[KnowledgeEntry, float]] = []
        for kind in sorted(kinds, key=lambda k: k.value):
            scored = [
                (item, score)
                for item in latest.values()
                if item.kind is kind and (score := similarity(item.signature, signature)) is not None
            ]
            scored.sort(
                key=lambda pair: (-pair[1], -pair[0].created_at.timestamp(), str(pair[0].knowledge_id))
            )
            found += scored[:limit_per_kind]
        return found
