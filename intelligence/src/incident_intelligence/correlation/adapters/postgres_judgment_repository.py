from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.correlation.application.ports import JudgedEvent
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident_root_cause import CandidateSelection
from incident_intelligence.correlation.domain.judgment import (
    Decision,
    EvidenceRef,
    Judgment,
    JudgmentEvidence,
)
from incident_intelligence.evidence.domain.evidence import EvidenceKind, RootCauseCandidate
from incident_intelligence.ingestion.domain.event import ErrorCategory

JUDGED_EVENT_SELECT = """
SELECT j.judgment_id, e.event_id, e.run_id, e.source, e.observed_at, e.service, e.error_code, e.category,
       e.message, j.method, j.fingerprint, j.incident_id, j.decision, j.repeat_of, j.processing_ms, j.llm_tokens,
       j.evidence, j.match_score
FROM judgment j
JOIN event e ON e.event_id = j.event_id
JOIN observation_run r ON r.run_id = e.run_id
"""
JUDGED_EVENT_ORDER = " ORDER BY r.started_at, e.observed_at, e.source"


class PostgresJudgmentRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def add(self, judgment: Judgment) -> None:
        self._connection.execute(
            """
            INSERT INTO judgment (judgment_id, event_id, method, fingerprint, decision, incident_id, repeat_of,
                                  processing_ms, llm_tokens, judged_at, evidence, match_score)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                judgment.judgment_id,
                judgment.event_id,
                judgment.method.value,
                judgment.fingerprint,
                judgment.decision.value,
                judgment.incident_id,
                judgment.repeat_of,
                judgment.processing_ms,
                judgment.llm_tokens,
                judgment.judged_at,
                Jsonb(evidence_document(judgment.evidence)) if judgment.evidence else None,
                judgment.match_score,
            ),
        )

    def judged_run_ids(self, method: FingerprintMethod) -> set[str]:
        rows = self._connection.execute(
            "SELECT DISTINCT e.run_id FROM judgment j JOIN event e ON e.event_id = j.event_id WHERE j.method = %s",
            (method.value,),
        ).fetchall()
        return {row[0] for row in rows}

    def delete_method(self, method: FingerprintMethod) -> int:
        return self._connection.execute("DELETE FROM judgment WHERE method = %s", (method.value,)).rowcount

    def list_judged_events(
        self, method: FingerprintMethod, decisions: frozenset[Decision] | None = None
    ) -> list[JudgedEvent]:
        query = JUDGED_EVENT_SELECT + " WHERE j.method = %s"
        params: list[Any] = [method.value]
        if decisions:
            query += " AND j.decision = ANY(%s)"
            params.append([decision.value for decision in decisions])
        rows = self._connection.execute(query + JUDGED_EVENT_ORDER, params).fetchall()
        return [judged_event_of_row(row) for row in rows]

    def find_judged_event(self, judgment_id: UUID) -> JudgedEvent | None:
        row = self._connection.execute(
            JUDGED_EVENT_SELECT + " WHERE j.judgment_id = %s", (judgment_id,)
        ).fetchone()
        return judged_event_of_row(row) if row else None

    def find_first_event_of_incident(self, incident_id: UUID) -> JudgedEvent | None:
        row = self._connection.execute(
            JUDGED_EVENT_SELECT + " WHERE j.incident_id = %s AND j.decision IN ('NEW', 'REPEAT')",
            (incident_id,),
        ).fetchone()
        return judged_event_of_row(row) if row else None


def judged_event_of_row(row: tuple[Any, ...]) -> JudgedEvent:
    (
        judgment_id,
        event_id,
        run_id,
        source,
        observed_at,
        service,
        error_code,
        category,
        message,
        method,
        fingerprint,
        incident_id,
        decision,
        repeat_of,
        processing_ms,
        llm_tokens,
        evidence,
        match_score,
    ) = row
    return JudgedEvent(
        judgment_id=judgment_id,
        event_id=event_id,
        run_id=run_id,
        source=source,
        observed_at=observed_at,
        service=service,
        error_code=error_code,
        category=ErrorCategory(category) if category else None,
        message=message,
        method=FingerprintMethod(method),
        fingerprint=fingerprint,
        incident_id=incident_id,
        decision=Decision(decision),
        repeat_of=repeat_of,
        processing_ms=float(processing_ms),
        llm_tokens=int(llm_tokens),
        evidence=evidence_of_document(evidence) if evidence is not None else None,
        match_score=float(match_score) if match_score is not None else None,
    )


def _candidate_document(candidate: RootCauseCandidate | None) -> dict[str, str] | None:
    if candidate is None:
        return None
    return {
        "service": candidate.service,
        "operation": candidate.operation,
        "error_type": candidate.error_type,
    }


def evidence_document(evidence: JudgmentEvidence) -> dict[str, Any]:
    ref = evidence.ref
    return {
        "candidate": _candidate_document(evidence.candidate),
        "event_candidate": _candidate_document(evidence.event_candidate),
        "selection": evidence.selection.value if evidence.selection else None,
        "rule": evidence.rule,
        "ref": {
            "kind": ref.kind.value,
            "trace_id": ref.trace_id,
            "span_ids": list(ref.span_ids),
            "metric_signals": list(ref.metric_signals),
            "reason": ref.reason,
        },
    }


def evidence_of_document(document: dict[str, Any]) -> JudgmentEvidence:
    candidate = document.get("candidate")
    event_candidate = document.get("event_candidate")
    selection = document.get("selection")
    ref = document["ref"]
    return JudgmentEvidence(
        RootCauseCandidate(**candidate) if candidate else None,
        EvidenceRef(
            kind=EvidenceKind(ref["kind"]),
            trace_id=ref.get("trace_id"),
            span_ids=tuple(ref.get("span_ids") or ()),
            metric_signals=tuple(ref.get("metric_signals") or ()),
            reason=ref.get("reason"),
        ),
        event_candidate=RootCauseCandidate(**event_candidate) if event_candidate else None,
        selection=CandidateSelection(selection) if selection else None,
        rule=document.get("rule"),
    )
