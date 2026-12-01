"""Planner 지식 조회 (P6-03): investigation 포트 `KnowledgeSource` 구현.

Context 서명 → (종류, 키)별 최신 APPROVED 버전 중 서명 유사 항목(오류 유형 같음 + 연산 단어 공유), 종류별 상위 N.
CANDIDATE·REJECTED는 조회 대상 아님 (PROJECT.md §8.3: 승인된 지식만 사용). 원인 후보 없는 Context = 빈 목록.
"""

from collections.abc import Mapping
from types import MappingProxyType

from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.knowledge_hint import KnowledgeHint, KnowledgeMode
from incident_intelligence.knowledge.application.ports import KnowledgeRepository
from incident_intelligence.knowledge.domain.knowledge import IncidentSignature, KnowledgeKind

# 종류별 주입 상한 (초기값): STRATEGY 1 = 첫 조사 계획은 전략 하나만 따름
DEFAULT_LIMITS: Mapping[KnowledgeKind, int] = MappingProxyType(
    {KnowledgeKind.EPISODE: 3, KnowledgeKind.STRATEGY: 1, KnowledgeKind.REFUTATION: 3}
)
KIND_ORDER = (KnowledgeKind.EPISODE, KnowledgeKind.STRATEGY, KnowledgeKind.REFUTATION)


class RetrieveKnowledge:
    def __init__(
        self, repository: KnowledgeRepository, limits: Mapping[KnowledgeKind, int] = DEFAULT_LIMITS
    ) -> None:
        if any(limit < 1 for limit in limits.values()):
            raise ValueError("종류별 상한 ≥ 1")
        self._repository = repository
        self._limits = limits

    def retrieve(self, context: InvestigationContext, mode: KnowledgeMode) -> list[KnowledgeHint]:
        signature = IncidentSignature.from_context(context)
        if signature is None or mode is KnowledgeMode.NONE:
            return []
        hints: list[KnowledgeHint] = []
        for kind in KIND_ORDER:
            if kind.value not in mode.kinds:
                continue
            found = self._repository.find_similar(signature, [kind], self._limits[kind])
            hints += [item.hint(score) for item, score in found]
        return hints
