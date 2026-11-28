"""테스트 대역 (naming-reference §9): 검토 저장소의 메모리 구현."""

from uuid import UUID

from in_memory_correlation import InMemoryJudgmentRepository

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.review.domain.review import Review


class InMemoryReviewRepository:
    def __init__(self, judgments: InMemoryJudgmentRepository) -> None:
        self._judgments = judgments
        self.reviews: dict[UUID, Review] = {}

    def add(self, review: Review) -> None:
        if review.judgment_id in self.reviews:
            raise ValueError("review_judgment_id_key")
        self.reviews[review.judgment_id] = review

    def find_by_judgment(self, judgment_id: UUID) -> Review | None:
        return self.reviews.get(judgment_id)

    def list_by_method(self, method: FingerprintMethod) -> list[Review]:
        return [
            review
            for review in self.reviews.values()
            if self._judgments.judgments[review.judgment_id].method is method
        ]
