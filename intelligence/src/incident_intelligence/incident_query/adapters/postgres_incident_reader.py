"""PostgreSQL 읽기 전용 Incident 조회 (ADR-0069).

접속 계정은 SELECT 전용 역할 `intelligence_reader`(ADR-0073, 권한 경계)이고, 연결은 `default_transaction_read_only=on`으로
열려(심층 방어) INSERT·UPDATE·DDL이 DB에서 거절된다.
자동화 KPI 행은 `make kpi`와 같은 `PostgresMonitoringRepository.automation_kpi`를 재사용한다.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg import sql

from incident_intelligence.incident_query.application.ports import Scope
from incident_intelligence.incident_query.domain.incident import (
    IncidentRecord,
    RemediationSummary,
    TimelineEntry,
    TriageDecision,
)
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.automation_kpi import IncidentKpiRow
from incident_intelligence.persistence.database import CONNECT_TIMEOUT_SECONDS, database_url

SCHEMA_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
STATEMENT_TIMEOUT_MS = 8000
RECORDS_CAP = 5000
AUTOMATIC_ACTOR = "remediation"
HIDDEN_DETAIL_KEYS = frozenset({"series", "alerts", "event_id"})

RECORD_COLUMNS = """
SELECT i.incident_id, i.group_key, i.detected_at, i.repeat_of,
       (SELECT min(a.occurred_at) FROM alert a WHERE a.group_key = i.group_key) AS first_alert_at,
       (SELECT count(*) FROM alert a WHERE a.group_key = i.group_key) AS alert_count,
       t.action AS triage_action, t.reason AS triage_reason, t.correlated_to AS triage_correlated_to,
       t.detail ->> 'root_cause' AS triage_root_cause,
       (SELECT j.root_cause FROM alert_judgment j
         WHERE j.incident_id = i.incident_id AND j.root_cause IS NOT NULL
         ORDER BY j.judged_at LIMIT 1) AS judged_root_cause,
       r.remediation_id, r.runbook, r.level, r.state, r.confidence, r.novelty,
       r.reason AS remediation_reason, r.root_service, r.proposed_at, r.finished_at,
       COALESCE((SELECT count(*) FROM remediation_transition x
                  WHERE x.remediation_id = r.remediation_id AND x.actor <> %(auto)s), 0) AS human_interventions,
       COALESCE((SELECT count(*) FROM remediation_transition x
                  WHERE x.remediation_id = r.remediation_id AND x.to_state = 'ROLLED_BACK'), 0) AS rollbacks
FROM alert_incident i
LEFT JOIN remediation r ON r.incident_id = i.incident_id
LEFT JOIN LATERAL (
    SELECT d.action, d.reason, d.correlated_to, d.detail
    FROM automation_decision d
    WHERE d.stage = 'TRIAGE' AND d.incident_id = i.incident_id
    ORDER BY d.decided_at DESC, d.id DESC LIMIT 1
) t ON true
"""


def connect_read_only(schema: str, url: str | None = None) -> psycopg.Connection:
    """읽기 전용 세션. 스키마 이름은 식별자 형식 검증 후 search_path에 지정."""
    if not SCHEMA_NAME.match(schema):
        raise ValueError(f"스키마 이름 형식 오류: {schema!r}")
    options = f"-c search_path={schema} -c default_transaction_read_only=on -c statement_timeout={STATEMENT_TIMEOUT_MS}"
    return psycopg.connect(
        url or database_url(), autocommit=True, connect_timeout=CONNECT_TIMEOUT_SECONDS, options=options
    )


class PostgresScopeCatalog:
    """Incident·조치 테이블을 모두 가진 스키마와 Incident 수."""

    def __init__(self, url: str | None = None) -> None:
        self._url = url

    def scopes(self) -> list[Scope]:
        with connect_read_only("public", self._url) as connection:
            names = [
                str(row[0])
                for row in connection.execute(
                    """
                    SELECT table_schema FROM information_schema.tables
                    WHERE table_name IN ('alert_incident', 'remediation')
                    GROUP BY table_schema HAVING count(*) = 2
                    ORDER BY (table_schema = 'public') DESC, table_schema
                    """
                ).fetchall()
            ]
            if not names:
                return []
            counts_query = sql.SQL(" UNION ALL ").join(
                sql.SQL("SELECT {name} AS schema, count(*) AS incidents FROM {schema}.alert_incident").format(
                    name=sql.Literal(name), schema=sql.Identifier(name)
                )
                for name in names
            )
            counts = {str(row[0]): int(row[1]) for row in connection.execute(counts_query).fetchall()}
        return [Scope(name, counts[name]) for name in names]


class PostgresIncidentReader:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def records_since(self, since: datetime) -> list[IncidentRecord]:
        rows = self._rows(
            RECORD_COLUMNS + "WHERE i.detected_at >= %(since)s ORDER BY i.detected_at DESC, i.incident_id"
            f" LIMIT {RECORDS_CAP}",
            {"since": since, "auto": AUTOMATIC_ACTOR},
        )
        return [_record_of_row(row) for row in rows]

    def find_record(self, incident_id: UUID) -> IncidentRecord | None:
        rows = self._rows(
            RECORD_COLUMNS + "WHERE i.incident_id = %(id)s", {"id": incident_id, "auto": AUTOMATIC_ACTOR}
        )
        return _record_of_row(rows[0]) if rows else None

    def trace_ids(self, group_keys: list[str]) -> dict[str, str]:
        if not group_keys:
            return {}
        rows = self._rows(
            """
            SELECT DISTINCT ON (a.group_key) a.group_key, COALESCE(v.trace_id, e.trace_id) AS trace_id
            FROM alert a
            JOIN event e ON e.event_id = a.event_id
            LEFT JOIN event_evidence v ON v.event_id = a.event_id AND v.kind = 'TRACE'
            WHERE a.group_key = ANY(%(keys)s) AND COALESCE(v.trace_id, e.trace_id) IS NOT NULL
            ORDER BY a.group_key, a.occurred_at, a.alert_key
            """,
            {"keys": group_keys},
        )
        return {str(row["group_key"]): str(row["trace_id"]) for row in rows}

    def timeline(self, record: IncidentRecord, alert_limit: int) -> tuple[list[TimelineEntry], bool]:
        entries: list[TimelineEntry] = []
        alert_rows = self._rows(
            """
            SELECT a.alert_key, a.occurred_at, d.reason, d.actor, d.detail,
                   COALESCE(d.detail ->> 'service', e.service) AS service
            FROM alert a
            JOIN event e ON e.event_id = a.event_id
            LEFT JOIN automation_decision d ON d.stage = 'DETECT' AND d.subject = a.alert_key
            WHERE a.group_key = %(group)s
            ORDER BY a.occurred_at, a.alert_key
            LIMIT %(limit)s
            """,
            {"group": record.group_key, "limit": alert_limit + 1},
        )
        truncated = len(alert_rows) > alert_limit
        for row in alert_rows[:alert_limit]:
            detail = _compact(row["detail"])
            entries.append(
                TimelineEntry(
                    at=row["occurred_at"],
                    kind="ALERT",
                    name=str((row["detail"] or {}).get("signal") or row["reason"] or "ALERT"),
                    actor=str(row["actor"] or "watch"),
                    service=row["service"],
                    reason=row["reason"],
                    detail=detail,
                )
            )
        for row in self._rows(
            """
            SELECT action, reason, actor, detail, decided_at
            FROM automation_decision
            WHERE stage = 'TRIAGE' AND incident_id = %(id)s
            ORDER BY decided_at, id
            """,
            {"id": record.incident_id},
        ):
            entries.append(
                TimelineEntry(
                    at=row["decided_at"],
                    kind="TRIAGE",
                    name=str(row["action"]),
                    actor=str(row["actor"]),
                    reason=row["reason"],
                    detail=_compact(row["detail"]),
                )
            )
        if record.remediation is not None:
            for row in self._rows(
                """
                SELECT from_state, to_state, actor, reason, detail, at
                FROM remediation_transition
                WHERE remediation_id = %(id)s
                ORDER BY at, id
                """,
                {"id": record.remediation.remediation_id},
            ):
                entries.append(
                    TimelineEntry(
                        at=row["at"],
                        kind="REMEDIATION",
                        name=str(row["to_state"]),
                        actor=str(row["actor"]),
                        human=row["actor"] != AUTOMATIC_ACTOR,
                        reason=row["reason"],
                        detail=_compact(row["detail"]),
                    )
                )
        entries.sort(key=lambda entry: entry.at)
        return entries, truncated

    def kpi_rows(self, since: datetime) -> list[IncidentKpiRow]:
        return PostgresMonitoringRepository(self._connection).automation_kpi(since)

    def _rows(self, query: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        cursor = self._connection.execute(query, parameters)
        names = [column.name for column in cursor.description or ()]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _compact(detail: Any) -> dict[str, Any]:
    if not isinstance(detail, dict):
        return {}
    return {key: value for key, value in detail.items() if key not in HIDDEN_DETAIL_KEYS}


def _record_of_row(row: dict[str, Any]) -> IncidentRecord:
    triage = (
        TriageDecision(
            action=str(row["triage_action"]),
            reason=str(row["triage_reason"]),
            correlated_to=row["triage_correlated_to"],
            root_cause=row["triage_root_cause"],
        )
        if row["triage_action"] is not None
        else None
    )
    remediation = (
        RemediationSummary(
            remediation_id=row["remediation_id"],
            runbook=row["runbook"],
            level=int(row["level"]),
            state=str(row["state"]),
            confidence=str(row["confidence"]),
            novelty=str(row["novelty"]),
            reason=row["remediation_reason"],
            root_service=row["root_service"],
            proposed_at=row["proposed_at"],
            finished_at=row["finished_at"],
        )
        if row["remediation_id"] is not None
        else None
    )
    return IncidentRecord(
        incident_id=row["incident_id"],
        group_key=str(row["group_key"]),
        detected_at=row["detected_at"],
        first_alert_at=row["first_alert_at"],
        alert_count=int(row["alert_count"]),
        repeat_of=row["repeat_of"],
        triage=triage,
        remediation=remediation,
        judged_root_cause=row["judged_root_cause"],
        human_interventions=int(row["human_interventions"]),
        rollbacks=int(row["rollbacks"]),
    )
