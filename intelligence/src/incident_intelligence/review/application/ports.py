"""review 포트: 검토 기록 저장소. 판정 조회는 correlation 포트(`JudgmentRepository`) 사용."""

from typing import Protocol
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.review.domain.review import Review


class ReviewRepository(Protocol):
    def add(self, review: Review) -> None: ...

    def find_by_judgment(self, judgment_id: UUID) -> Review | None: ...

    def list_by_method(self, method: FingerprintMethod) -> list[Review]: ...
