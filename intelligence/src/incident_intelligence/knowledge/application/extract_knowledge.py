"""경험 추출 유스케이스 (P6-02): label 묶음의 Investigation → 지식 후보(CANDIDATE) 저장. 재실행 멱등.

| 기존 기록 | 처리 | 집계 |
| --- | --- | --- |
| 같은 (종류, 키) 없음 | 버전 1 CANDIDATE 생성 | created |
| 같은 내용 버전이 CANDIDATE | 출처 Investigation 추가 (이미 있으면 변화 없음) | merged · unchanged |
| 같은 내용 버전이 검토 완료(APPROVED·REJECTED) | 변화 없음 (검토 근거 고정) | unchanged |
| 내용이 다른 버전만 존재 | 최신 버전 + 1 CANDIDATE 생성 | created |
"""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from incident_intelligence.investigation.application.ports import InvestigationRepository
from incident_intelligence.investigation.domain.investigation import Investigation
from incident_intelligence.knowledge.application.ports import IncidentContextSource, KnowledgeRepository
from incident_intelligence.knowledge.domain.extraction import (
    NO_SIGNATURE,
    KnowledgeCandidate,
    extract,
    skip_reason,
)
from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeStatus,
    SourceInvestigation,
    content_hash,
)


@dataclass
class ExtractionResult:
    investigations: int = 0
    created: Counter[str] = field(default_factory=Counter)  # 종류별
    merged: int = 0
    unchanged: int = 0
    skipped: Counter[str] = field(default_factory=Counter)  # 사유별

    def to_dict(self) -> dict[str, object]:
        return {
            "investigations": self.investigations,
            "created": dict(sorted(self.created.items())),
            "merged": self.merged,
            "unchanged": self.unchanged,
            "skipped": dict(sorted(self.skipped.items())),
        }


def source_of(investigation: Investigation) -> SourceInvestigation:
    root: Mapping[str, object] | None = (investigation.decision or {}).get("root_cause")
    return SourceInvestigation(
        investigation_id=investigation.investigation_id,
        run_id=investigation.run_id,
        incident_id=investigation.incident_id,
        incident_started_at=investigation.incident_started_at,
        label=investigation.label,
        root_cause_service=str(root["service"]) if root else None,
    )


class ExtractKnowledge:
    def __init__(
        self,
        investigations: InvestigationRepository,
        contexts: IncidentContextSource,
        repository: KnowledgeRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._investigations = investigations
        self._contexts = contexts
        self._repository = repository
        self._clock = clock

    def execute(self, label: str) -> ExtractionResult:
        result = ExtractionResult()
        for investigation in self._investigations.list_investigations(label):
            result.investigations += 1
            reason = skip_reason(investigation)
            if reason is not None:
                result.skipped[reason] += 1
                continue
            context = self._contexts.build(investigation.incident_id)
            if IncidentSignature.from_context(context) is None:
                result.skipped[NO_SIGNATURE] += 1
                continue
            steps = self._investigations.list_steps(investigation.investigation_id)
            source = source_of(investigation)
            for candidate in extract(investigation, steps, context):
                self._store(candidate, source, result)
        return result

    def _store(
        self, candidate: KnowledgeCandidate, source: SourceInvestigation, result: ExtractionResult
    ) -> None:
        versions = self._repository.versions(candidate.kind, candidate.key)
        digest = content_hash(candidate.kind, candidate.key, candidate.content)
        same = next((item for item in versions if item.content_hash == digest), None)
        if same is not None:
            if same.status is KnowledgeStatus.CANDIDATE and self._repository.add_source(
                same.knowledge_id, source
            ):
                result.merged += 1
            else:
                result.unchanged += 1
            return
        now = self._clock()
        self._repository.add(
            KnowledgeEntry(
                knowledge_id=uuid4(),
                kind=KnowledgeKind(candidate.kind),
                key=candidate.key,
                version=(versions[0].version + 1) if versions else 1,
                status=KnowledgeStatus.CANDIDATE,
                signature=candidate.signature,
                content=candidate.content,
                sources=(source,),
                created_at=now,
                updated_at=now,
            )
        )
        result.created[candidate.kind.value] += 1
