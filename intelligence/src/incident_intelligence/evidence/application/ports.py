"""evidence 포트: 실행별 trace·지표 스냅샷 원본과 Event 근거 저장소."""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from incident_intelligence.evidence.domain.evidence import EventEvidence
from incident_intelligence.evidence.domain.metric import MetricSnapshot
from incident_intelligence.evidence.domain.trace import TraceIndex


class TraceSource(Protocol):
    def read_traces(self, run_id: str) -> TraceIndex | None:
        """실행 1개의 trace 전체. trace 파일 부재면 None."""
        ...


class MetricSnapshotSource(Protocol):
    def read_snapshots(self, run_id: str) -> list[MetricSnapshot]:
        """실행 1개의 지표 스냅샷 전체. 부재면 빈 목록."""
        ...


class EvidenceRepository(Protocol):
    def replace_run(self, run_id: str, evidences: list[EventEvidence]) -> None:
        """실행 1개의 Event 근거 전체 교체 (재수집 멱등)."""
        ...

    def collected_run_ids(self) -> set[str]: ...

    def list_run(self, run_id: str) -> dict[UUID, EventEvidence]:
        """event_id → 근거."""
        ...

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        """지정 Event의 근거 (event_id → 근거, 미수집 Event 제외)."""
        ...
