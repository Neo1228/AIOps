"""지식 내보내기 (공유 계약 `contracts/events/knowledge-export.v1.schema.json`, 한 줄 = 지식 버전 1건).

소비: 검토 대역(평가기 `--knowledge-candidates`), 담당자 검토 자료. `claim_service`·출처별 확정 원인 = 검토 판단 입력.
"""

from datetime import UTC
from typing import Any

from incident_intelligence.knowledge.application.ports import KnowledgeRepository
from incident_intelligence.knowledge.domain.knowledge import KnowledgeEntry, KnowledgeKind, KnowledgeStatus


def export_record(item: KnowledgeEntry) -> dict[str, Any]:
    return {
        "knowledge_id": str(item.knowledge_id),
        "kind": item.kind.value,
        "key": item.key,
        "version": item.version,
        "status": item.status.value,
        "signature": item.signature.to_dict(),
        "claim_service": item.claim_service,
        "content": dict(item.content),
        "sources": [
            {
                "investigation_id": str(source.investigation_id),
                "run_id": source.run_id,
                "incident_id": str(source.incident_id),
                "incident_started_at": source.incident_started_at.astimezone(UTC).isoformat(),
                "label": source.label,
                "root_cause_service": source.root_cause_service,
            }
            for source in item.sources
        ],
        "created_at": item.created_at.astimezone(UTC).isoformat(),
    }


def export_knowledge(
    repository: KnowledgeRepository, status: KnowledgeStatus | None = None, kind: KnowledgeKind | None = None
) -> list[dict[str, Any]]:
    return [export_record(item) for item in repository.list_items(status, kind)]
