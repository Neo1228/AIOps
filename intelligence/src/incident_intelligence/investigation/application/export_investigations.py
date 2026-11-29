"""Investigation 내보내기 (공유 계약 `contracts/events/investigation-export.v1.schema.json`, 한 줄 = Investigation 1건).

종료 전(PENDING·RUNNING) Investigation도 출력 (복구 실패 집계용): 결정 필드 null·빈 목록·0.
`knowledge_mode`·`knowledge_items` (P6-03, 계약 선택 필드): 설정 기록 없는 Phase 6 이전 Investigation = `none`·빈 목록.
"""

from datetime import UTC
from typing import Any

from incident_intelligence.investigation.application.ports import InvestigationRepository
from incident_intelligence.investigation.domain.investigation import Investigation, InvestigationStatus

EXPORT_FIELDS = (
    "investigation_id",
    "incident_id",
    "run_id",
    "incident_started_at",
    "label",
    "mode",
    "fault_profile",
    "status",
    "root_cause",
    "confidence",
    "reason",
    "cited_evidence_ids",
    "lookup_failures",
    "missing_evidence",
    "unverified_hypotheses",
    "injected_faults",
    "attempts",
    "lease_recoveries",
    "iterations",
    "llm_calls",
    "llm_tokens",
    "tool_calls",
    "duration_ms",
    "model",
    "knowledge_mode",
    "knowledge_items",
)


def export_record(investigation: Investigation, lease_recoveries: int) -> dict[str, Any]:
    decision = dict(investigation.decision or {})
    profile = investigation.fault_profile
    record = {
        "investigation_id": str(investigation.investigation_id),
        "incident_id": str(investigation.incident_id),
        "run_id": investigation.run_id,
        "incident_started_at": investigation.incident_started_at.astimezone(UTC).isoformat(),
        "label": investigation.label,
        "mode": investigation.mode.value,
        "fault_profile": profile.get("name") if profile else None,
        "status": investigation.status.value,
        "root_cause": decision.get("root_cause"),
        "confidence": decision.get("confidence"),
        "reason": decision.get("reason"),
        "cited_evidence_ids": decision.get("cited_evidence_ids", []),
        "lookup_failures": decision.get("lookup_failures", []),
        "missing_evidence": decision.get("missing_evidence", []),
        "unverified_hypotheses": decision.get("unverified_hypotheses", []),
        "injected_faults": decision.get("injected_faults", []),
        "attempts": investigation.attempt,
        "lease_recoveries": lease_recoveries,
        "iterations": decision.get("iterations", 0),
        "llm_calls": decision.get("llm_calls", 0),
        "llm_tokens": decision.get("llm_tokens", 0),
        "tool_calls": decision.get("tool_calls", 0),
        "duration_ms": decision.get("duration_ms"),
        "model": decision.get("model") or investigation.settings.get("model"),
        "knowledge_mode": investigation.settings.get("knowledge", "none"),
        "knowledge_items": decision.get("knowledge_items", []),
    }
    return {name: record[name] for name in EXPORT_FIELDS}


def export_investigations(
    repository: InvestigationRepository, label: str | None = None
) -> list[dict[str, Any]]:
    records = []
    for investigation in repository.list_investigations(label):
        recoveries = sum(
            1
            for transition in repository.list_transitions(investigation.investigation_id)
            if transition.from_status is InvestigationStatus.RUNNING
            and transition.to_status is InvestigationStatus.PENDING
        )
        records.append(export_record(investigation, recoveries))
    return records
