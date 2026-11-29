"""Event 근거 저장소 (PostgreSQL `event_evidence`)."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    MetricSignalRef,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)

COLUMNS = (
    "event_id, run_id, kind, candidate_service, candidate_operation, candidate_error_type, trace_id, trace_link, "
    "span_path, metric_signals, absence_reason, processing_ms, collected_at"
)


class PostgresEvidenceRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def replace_run(self, run_id: str, evidences: list[EventEvidence]) -> None:
        self._connection.execute("DELETE FROM event_evidence WHERE run_id = %s", (run_id,))
        if not evidences:
            return
        with self._connection.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO event_evidence ({COLUMNS}) VALUES ({', '.join(['%s'] * 13)})",
                [_row(evidence) for evidence in evidences],
            )

    def add(self, evidences: Sequence[EventEvidence]) -> None:
        """Event 근거 추가. 같은 Event 근거가 이미 있으면 유지 (실시간 수집 멱등, P7-02)."""
        if not evidences:
            return
        with self._connection.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO event_evidence ({COLUMNS}) VALUES ({', '.join(['%s'] * 13)}) "
                "ON CONFLICT (event_id) DO NOTHING",
                [_row(evidence) for evidence in evidences],
            )

    def collected_run_ids(self) -> set[str]:
        rows = self._connection.execute("SELECT DISTINCT run_id FROM event_evidence").fetchall()
        return {row[0] for row in rows}

    def list_run(self, run_id: str) -> dict[UUID, EventEvidence]:
        rows = self._connection.execute(
            f"SELECT {COLUMNS} FROM event_evidence WHERE run_id = %s", (run_id,)
        ).fetchall()
        return {row[0]: _evidence(row) for row in rows}

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        if not event_ids:
            return {}
        rows = self._connection.execute(
            f"SELECT {COLUMNS} FROM event_evidence WHERE event_id = ANY(%s)", (list(event_ids),)
        ).fetchall()
        return {row[0]: _evidence(row) for row in rows}


def _row(evidence: EventEvidence) -> tuple[Any, ...]:
    candidate = evidence.candidate
    return (
        evidence.event_id,
        evidence.run_id,
        evidence.kind.value,
        candidate.service if candidate else None,
        candidate.operation if candidate else None,
        candidate.error_type if candidate else None,
        evidence.trace_id,
        evidence.trace_link.value if evidence.trace_link else None,
        Jsonb([step.__dict__ for step in evidence.span_path]),
        Jsonb([signal.__dict__ for signal in evidence.metric_signals]),
        evidence.absence_reason,
        evidence.processing_ms,
        evidence.collected_at,
    )


def _evidence(row: tuple[Any, ...]) -> EventEvidence:
    (
        event_id,
        run_id,
        kind,
        service,
        operation,
        error_type,
        trace_id,
        trace_link,
        span_path,
        metric_signals,
        absence_reason,
        processing_ms,
        collected_at,
    ) = row
    return EventEvidence(
        event_id=event_id,
        run_id=run_id,
        kind=EvidenceKind(kind),
        candidate=RootCauseCandidate(service, operation, error_type) if service else None,
        collected_at=collected_at,
        processing_ms=float(processing_ms),
        trace_id=trace_id,
        trace_link=TraceLink(trace_link) if trace_link else None,
        span_path=tuple(SpanStep(**step) for step in span_path),
        metric_signals=tuple(MetricSignalRef(**signal) for signal in metric_signals),
        absence_reason=absence_reason,
    )
