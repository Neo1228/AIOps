"""감지·실시간 근거·분류 저장소 (PostgreSQL `automation_decision`, `event`, `event_evidence`, 알림 큐 표 조회)."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.alert_processing.domain.alert import Alert
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.evidence.domain.evidence import EventEvidence
from incident_intelligence.ingestion.adapters.postgres_event_repository import (
    EVENT_COLUMNS,
    PostgresEventRepository,
    event_of_row,
)
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.application.automation_kpi import IncidentKpiRow
from incident_intelligence.monitoring.application.ports import Detection, TriageSnapshot
from incident_intelligence.monitoring.domain.detection import Signal
from incident_intelligence.monitoring.domain.fault_correlation import (
    FAULT_PRIMARY_ACTIONS,
    AlertRef,
    JudgedAlert,
    TriageRecord,
    assemble,
    members_of,
)
from incident_intelligence.monitoring.domain.triage import AutomationDecision, Stage

DECISION_COLUMNS = (
    "stage, subject, action, reason, actor, incident_id, group_key, signature, repeat_of, detail, decided_at,"
    " correlated_to"
)

# 판정된 알림 (IGNORED 제외): onset ≥ since 또는 미분류 구성원 소속. 근거 경로 서비스 = event_evidence.span_path
JUDGED_ALERTS = """
SELECT a.alert_key, a.group_key, a.occurred_at,
       COALESCE(d.detail ->> 'signal', e.error_code, ''), COALESCE(d.detail ->> 'service', e.service),
       (d.detail ->> 'threshold')::float, j.root_cause, j.judged_at, j.incident_id, i.detected_at,
       ARRAY(SELECT DISTINCT s ->> 'service' FROM jsonb_array_elements(COALESCE(v.span_path, '[]'::jsonb)) s
             WHERE s ->> 'service' IS NOT NULL)
FROM alert a
JOIN event e ON e.event_id = a.event_id
JOIN alert_judgment j ON j.alert_key = a.alert_key
LEFT JOIN alert_incident i ON i.incident_id = j.incident_id
LEFT JOIN automation_decision d ON d.stage = 'DETECT' AND d.subject = a.alert_key
LEFT JOIN event_evidence v ON v.event_id = a.event_id
WHERE j.decision <> 'IGNORED'
  AND (a.occurred_at >= %(since)s OR NOT EXISTS (
      SELECT 1 FROM automation_decision t
      WHERE t.stage = 'TRIAGE' AND t.subject = CASE WHEN j.incident_id IS NULL THEN 'deferred:' || a.group_key
                                                    ELSE 'incident:' || j.incident_id::text END))
ORDER BY a.occurred_at, a.alert_key
"""


class PostgresMonitoringRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection
        self._events = PostgresEventRepository(connection)
        self._evidence = PostgresEvidenceRepository(connection)

    def transaction(self) -> AbstractContextManager[object]:
        return self._connection.transaction()

    # --- 감지 ---

    def save_run(self, run: ObservationRun) -> None:
        self._events.save_run(run)

    def record_detection(self, alert: Alert, decision: AutomationDecision) -> bool:
        event = alert.event
        self._connection.execute(
            f"INSERT INTO event ({EVENT_COLUMNS}) VALUES ({', '.join(['%s'] * 13)}) ON CONFLICT DO NOTHING",
            (
                event.event_id,
                event.run_id,
                event.source,
                event.observed_at,
                event.service,
                event.logger,
                event.level,
                event.error_code,
                event.category.value if event.category else None,
                event.message,
                event.trace_id,
                event.exception_class,
                event.http_status,
            ),
        )
        return self.add_decision(decision)

    # --- 실시간 근거 ---

    def list_events(self, event_ids: Sequence[UUID]) -> dict[UUID, EventEvidence]:
        return self._evidence.list_events(event_ids)

    def add(self, evidences: Sequence[EventEvidence]) -> None:
        self._evidence.add(evidences)

    def detections(self, event_ids: Sequence[UUID]) -> dict[UUID, Detection]:
        if not event_ids:
            return {}
        columns = ", ".join(f"e.{column.strip()}" for column in EVENT_COLUMNS.split(","))
        rows = self._connection.execute(
            f"""
            SELECT {columns}, d.detail
            FROM event e
            JOIN automation_decision d ON d.stage = 'DETECT' AND (d.detail ->> 'event_id')::uuid = e.event_id
            WHERE e.event_id = ANY(%s)
            """,
            (list(event_ids),),
        ).fetchall()
        detections: dict[UUID, Detection] = {}
        for row in rows:
            event, detail = event_of_row(row[:-1]), row[-1]
            threshold = detail.get("threshold")
            detections[event.event_id] = Detection(
                event,
                Signal(detail["signal"]),
                detail.get("resource"),
                float(detail["value"]),
                detail["series"],
                float(threshold) if threshold is not None else None,
            )
        return detections

    # --- 분류 (장애 상관) ---

    def triage_snapshot(self, since: datetime) -> TriageSnapshot:
        rows = [
            JudgedAlert(
                alert=AlertRef(row[0], row[3], row[4], row[2], row[5], row[6]),
                group_key=row[1],
                judged_at=row[7],
                incident_id=row[8],
                incident_detected_at=row[9],
                path_services=frozenset(row[10]),
            )
            for row in self._connection.execute(JUDGED_ALERTS, {"since": since}).fetchall()
        ]
        records = [
            TriageRecord(row[0], row[1], row[2], row[3], row[4])
            for row in self._connection.execute(
                "SELECT subject, action, reason, incident_id, correlated_to FROM automation_decision "
                "WHERE stage = 'TRIAGE' AND decided_at >= %s ORDER BY decided_at, id",
                (since,),
            ).fetchall()
        ]
        # 조치 활동 시각 (V0012 remediation): 진행 중 = 지금, 종료 = 종료 시각 → 상관 시간 범위 연장
        activity = dict(
            self._connection.execute(
                "SELECT incident_id, COALESCE(finished_at, now()) FROM remediation WHERE proposed_at >= %s",
                (since,),
            ).fetchall()
        )
        resolved = [
            row[0]
            for row in self._connection.execute(
                "SELECT incident_id FROM remediation WHERE state = 'VERIFIED' AND proposed_at >= %s", (since,)
            ).fetchall()
        ]
        pending, faults = assemble(members_of(rows), records, activity, resolved)
        return TriageSnapshot(pending, faults)

    def first_incident_with_signature(self, signature: str) -> UUID | None:
        row = self._connection.execute(
            "SELECT incident_id FROM automation_decision "
            "WHERE stage = 'TRIAGE' AND signature = %s AND incident_id IS NOT NULL AND action = ANY(%s) "
            "ORDER BY decided_at, id LIMIT 1",
            (signature, sorted(FAULT_PRIMARY_ACTIONS)),
        ).fetchone()
        return row[0] if row else None

    def add_decision(self, decision: AutomationDecision) -> bool:
        cursor = self._connection.execute(
            f"INSERT INTO automation_decision ({DECISION_COLUMNS}) VALUES ({', '.join(['%s'] * 12)}) "
            "ON CONFLICT (stage, subject) DO NOTHING",
            (
                decision.stage.value,
                decision.subject,
                decision.action.value,
                decision.reason,
                decision.actor,
                decision.incident_id,
                decision.group_key,
                decision.signature,
                decision.repeat_of,
                Jsonb(dict(decision.detail)),
                decision.decided_at,
                decision.correlated_to,
            ),
        )
        return cursor.rowcount == 1

    # --- 내보내기 (P7-03·P8-03 측정 입력) ---

    def export(self) -> dict[str, list[dict[str, Any]]]:
        """감지 알림, Incident(그룹 최초 onset·근거 종류), 자동 결정 전체. 시각은 ISO 문자열."""
        alerts = self._rows(
            """
            SELECT a.alert_key, a.group_key, a.occurred_at AS onset, a.first_sent_at AS sent_at, a.received_at,
                   d.detail ->> 'signal' AS signal, d.detail ->> 'service' AS service,
                   (d.detail ->> 'value')::float AS value, (d.detail ->> 'baseline')::float AS baseline,
                   (d.detail ->> 'threshold')::float AS threshold, j.decision, j.root_cause, j.incident_id
            FROM alert a
            JOIN automation_decision d ON d.stage = 'DETECT' AND d.subject = a.alert_key
            LEFT JOIN alert_judgment j ON j.alert_key = a.alert_key
            ORDER BY a.occurred_at, a.alert_key
            """
        )
        incidents = self._rows(
            """
            SELECT i.incident_id, i.group_key, i.fingerprint, i.detected_at, i.repeat_of,
                   (SELECT min(a.occurred_at) FROM alert a WHERE a.group_key = i.group_key) AS first_onset,
                   (SELECT j.root_cause FROM alert_judgment j WHERE j.incident_id = i.incident_id
                    ORDER BY j.judged_at LIMIT 1) AS root_cause,
                   (SELECT array_agg(DISTINCT v.kind) FROM alert_judgment j JOIN alert a ON a.alert_key = j.alert_key
                    JOIN event_evidence v ON v.event_id = a.event_id WHERE j.incident_id = i.incident_id)
                    AS evidence_kinds
            FROM alert_incident i
            ORDER BY i.detected_at, i.incident_id
            """
        )
        decisions = self._rows(
            f"SELECT id, {DECISION_COLUMNS} FROM automation_decision WHERE stage = %s ORDER BY decided_at, id",
            (Stage.TRIAGE.value,),
        )
        return {"alerts": alerts, "incidents": incidents, "decisions": decisions}

    def automation_kpi(self, since: datetime) -> list[IncidentKpiRow]:
        rows = self._rows(
            """
            SELECT i.incident_id, i.detected_at,
                   (SELECT min(a.occurred_at) FROM alert a WHERE a.group_key = i.group_key) AS first_alert_at,
                   r.level, r.state, r.finished_at,
                   COALESCE((SELECT count(*) FROM remediation_transition t
                             WHERE t.remediation_id = r.remediation_id
                               AND t.actor <> 'remediation'), 0) AS human_interventions,
                   COALESCE((SELECT count(*) FROM remediation_transition t
                             WHERE t.remediation_id = r.remediation_id
                               AND t.to_state = 'ROLLED_BACK'), 0) AS rollbacks,
                   COALESCE((SELECT count(*) FROM automation_decision d
                             WHERE d.stage = 'TRIAGE' AND d.incident_id = i.incident_id
                               AND d.action = 'PAGE'), 0) AS page_decisions
            FROM alert_incident i
            LEFT JOIN remediation r ON r.incident_id = i.incident_id
            WHERE i.detected_at >= %s
            ORDER BY i.detected_at, i.incident_id
            """,
            (since,),
        )
        return [
            IncidentKpiRow(
                incident_id=str(row["incident_id"]),
                detected_at=datetime.fromisoformat(str(row["detected_at"])),
                first_alert_at=(
                    datetime.fromisoformat(str(row["first_alert_at"])) if row["first_alert_at"] else None
                ),
                level=int(row["level"]) if row["level"] is not None else None,
                state=str(row["state"]) if row["state"] is not None else None,
                finished_at=(datetime.fromisoformat(str(row["finished_at"])) if row["finished_at"] else None),
                human_interventions=int(row["human_interventions"]),
                rollbacks=int(row["rollbacks"]),
                page_decisions=int(row["page_decisions"]),
            )
            for row in rows
        ]

    def _rows(self, query: str, parameters: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cursor = self._connection.execute(query, parameters)
        names = [column.name for column in cursor.description or ()]
        return [
            {name: _plain(value) for name, value in zip(names, row, strict=True)} for row in cursor.fetchall()
        ]


def _plain(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value
