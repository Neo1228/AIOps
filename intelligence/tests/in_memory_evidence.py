"""테스트 대역 (naming-reference §9): Event 근거 저장소·trace·지표 원본의 메모리 구현."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from incident_intelligence.evidence.domain.evidence import EventEvidence
from incident_intelligence.evidence.domain.metric import MetricSnapshot
from incident_intelligence.evidence.domain.trace import TraceIndex


class InMemoryEvidenceRepository:
    def __init__(self) -> None:
        self.evidences: dict[UUID, EventEvidence] = {}

    def replace_run(self, run_id: str, evidences: list[EventEvidence]) -> None:
        self.evidences = {key: value for key, value in self.evidences.items() if value.run_id != run_id}
        for evidence in evidences:
            self.evidences[evidence.event_id] = evidence

    def collected_run_ids(self) -> set[str]:
        return {evidence.run_id for evidence in self.evidences.values()}

    def list_run(self, run_id: str) -> dict[UUID, EventEvidence]:
        return {key: value for key, value in self.evidences.items() if value.run_id == run_id}

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        return {key: self.evidences[key] for key in event_ids if key in self.evidences}


@dataclass
class FixedTraceSource:
    indexes: dict[str, TraceIndex] = field(default_factory=dict)

    def read_traces(self, run_id: str) -> TraceIndex | None:
        return self.indexes.get(run_id)


@dataclass
class FixedMetricSnapshotSource:
    snapshots: dict[str, list[MetricSnapshot]] = field(default_factory=dict)

    def read_snapshots(self, run_id: str) -> list[MetricSnapshot]:
        return self.snapshots.get(run_id, [])
