"""알림·그룹 작업 큐·그룹 분석 저장소 (PostgreSQL V0009 `alert`, `alert_group_job`, `alert_analysis`,
`alert_incident`, `alert_judgment`, `alert_dead_letter`).

- 수신: 알림 INSERT `ON CONFLICT (alert_key) DO NOTHING`(멱등) + 그룹 작업 UPSERT(alert_count 증가, DONE → PENDING) 한 트랜잭션
- 획득: `FOR UPDATE SKIP LOCKED` 1건 + lease(소유자·만료). 만료 RUNNING도 획득 대상 (강제 종료 복구)
- 완료: 상태·소유자·만료 조건부 UPDATE. alert_count는 행 자체 값 → 동시 수신과 경합해도 갱신 후 값으로 판정
"""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg

from incident_intelligence.alert_processing.domain.alert import Alert, GroupJob, IngestOutcome, JobStatus
from incident_intelligence.alert_processing.domain.analysis import AlertIncident, AlertJudgment, GroupAnalysis
from incident_intelligence.alert_processing.domain.group_judgment import GroupMember
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event

INSERT_ALERT = """
INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, first_sent_at, received_at)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (alert_key) DO NOTHING
"""

UPSERT_JOB = """
INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at)
VALUES (%(group_key)s, 'PENDING', 1, %(available_at)s, %(now)s, %(now)s)
ON CONFLICT (group_key) DO UPDATE SET
    alert_count = alert_group_job.alert_count + 1,
    status = CASE WHEN alert_group_job.status = 'DONE' THEN 'PENDING' ELSE alert_group_job.status END,
    available_at = CASE WHEN alert_group_job.status = 'DONE' THEN EXCLUDED.available_at
                        ELSE alert_group_job.available_at END,
    updated_at = EXCLUDED.updated_at
"""

CLAIM = """
WITH candidate AS (
    SELECT group_key, status AS previous FROM alert_group_job
    WHERE (status = 'PENDING' AND available_at <= %(now)s) OR (status = 'RUNNING' AND lease_expires_at <= %(now)s)
    ORDER BY available_at
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
UPDATE alert_group_job AS job
SET status = 'RUNNING', attempt = job.attempt + 1, lease_owner = %(owner)s, lease_expires_at = %(expires_at)s,
    updated_at = %(now)s
FROM candidate
WHERE job.group_key = candidate.group_key
RETURNING job.group_key, job.status, job.alert_count, job.judged_count, job.attempt, job.lease_owner,
    job.lease_expires_at, candidate.previous
"""

MEMBERS = """
SELECT a.alert_key, e.event_id, e.run_id, e.source, e.observed_at, e.service, e.message, e.level, e.logger,
    e.error_code, e.category, e.trace_id, e.exception_class, e.http_status
FROM alert a JOIN event e ON e.event_id = a.event_id
WHERE a.group_key = %s
ORDER BY e.observed_at, a.alert_key
"""


class PostgresAlertRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def transaction(self) -> AbstractContextManager[object]:
        return self._connection.transaction()

    # --- 수신 ---

    def add_alert(self, alert: Alert, group_key: str, received_at: datetime) -> bool:
        cursor = self._connection.execute(INSERT_ALERT, _alert_row(alert, group_key, received_at))
        return cursor.rowcount == 1

    def enqueue(
        self, alert: Alert, group_key: str, received_at: datetime, available_at: datetime
    ) -> IngestOutcome:
        with self._connection.transaction():
            cursor = self._connection.execute(INSERT_ALERT, _alert_row(alert, group_key, received_at))
            if cursor.rowcount == 0:
                return IngestOutcome.DUPLICATE
            self._connection.execute(
                UPSERT_JOB, {"group_key": group_key, "available_at": available_at, "now": received_at}
            )
        return IngestOutcome.ACCEPTED

    def backlog(self) -> int:
        row = self._connection.execute(
            "SELECT coalesce(sum(alert_count - judged_count), 0) FROM alert_group_job "
            "WHERE status IN ('PENDING', 'RUNNING')"
        ).fetchone()
        return int(row[0]) if row else 0

    # --- 작업 큐 ---

    def claim(self, owner: str, now: datetime, ttl: timedelta) -> GroupJob | None:
        row = self._connection.execute(
            CLAIM, {"now": now, "owner": owner, "expires_at": now + ttl}
        ).fetchone()
        if row is None:
            return None
        key, status, alert_count, judged_count, attempt, lease_owner, lease_expires_at, previous = row
        return GroupJob(
            key,
            JobStatus(status),
            alert_count,
            judged_count,
            attempt,
            lease_owner,
            lease_expires_at,
            recovered=previous == JobStatus.RUNNING.value,
        )

    def complete_job(self, group_key: str, owner: str, judged_count: int, now: datetime) -> bool:
        cursor = self._connection.execute(
            """
            UPDATE alert_group_job
            SET status = CASE WHEN alert_count > %(judged)s THEN 'PENDING' ELSE 'DONE' END,
                judged_count = %(judged)s, attempt = 0, lease_owner = NULL, lease_expires_at = NULL,
                available_at = %(now)s, last_error = NULL, updated_at = %(now)s
            WHERE group_key = %(group_key)s AND status = 'RUNNING' AND lease_owner = %(owner)s
                AND lease_expires_at > %(now)s
            """,
            {"judged": judged_count, "now": now, "group_key": group_key, "owner": owner},
        )
        return cursor.rowcount == 1

    def fail(self, group_key: str, owner: str, error: str, now: datetime, retry_at: datetime | None) -> bool:
        with self._connection.transaction():
            row = self._connection.execute(
                """
                UPDATE alert_group_job
                SET status = %(status)s, available_at = coalesce(%(retry_at)s, available_at),
                    lease_owner = NULL, lease_expires_at = NULL, last_error = %(error)s, updated_at = %(now)s
                WHERE group_key = %(group_key)s AND status = 'RUNNING' AND lease_owner = %(owner)s
                RETURNING attempt
                """,
                {
                    "status": (JobStatus.PENDING if retry_at else JobStatus.DEAD).value,
                    "retry_at": retry_at,
                    "error": error,
                    "now": now,
                    "group_key": group_key,
                    "owner": owner,
                },
            ).fetchone()
            if row is None:
                return False
            if retry_at is None:
                self._connection.execute(
                    "INSERT INTO alert_dead_letter (group_key, attempt, last_error, dead_at) VALUES (%s, %s, %s, %s)",
                    (group_key, row[0], error, now),
                )
        return True

    def reprocess_dead_letters(self, now: datetime) -> list[str]:
        with self._connection.transaction():
            rows = self._connection.execute(
                """
                WITH letter AS (
                    UPDATE alert_dead_letter SET reprocessed_at = %(now)s
                    WHERE reprocessed_at IS NULL
                    RETURNING group_key
                )
                UPDATE alert_group_job SET status = 'PENDING', attempt = 0, available_at = %(now)s,
                    last_error = NULL, updated_at = %(now)s
                WHERE status = 'DEAD' AND group_key IN (SELECT group_key FROM letter)
                RETURNING group_key
                """,
                {"now": now},
            ).fetchall()
        return sorted(row[0] for row in rows)

    # --- 그룹 분석 ---

    def list_members(self, group_key: str) -> list[GroupMember]:
        rows = self._connection.execute(MEMBERS, (group_key,)).fetchall()
        return [GroupMember(row[0], _event(row[1:])) for row in rows]

    def judged_alert_keys(self, group_key: str) -> set[str]:
        rows = self._connection.execute(
            "SELECT j.alert_key FROM alert_judgment j JOIN alert a ON a.alert_key = j.alert_key "
            "WHERE a.group_key = %s",
            (group_key,),
        ).fetchall()
        return {row[0] for row in rows}

    def has_full_analysis(self, group_key: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM alert_analysis WHERE group_key = %s AND mode = 'QUEUE' AND kind = 'FULL'",
            (group_key,),
        ).fetchone()
        return row is not None

    def group_incidents(self, group_key: str) -> dict[str, UUID]:
        rows = self._connection.execute(
            "SELECT fingerprint, incident_id FROM alert_incident WHERE group_key = %s", (group_key,)
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def find_past_incident(self, fingerprint: str, group_key: str) -> UUID | None:
        row = self._connection.execute(
            "SELECT incident_id FROM alert_incident WHERE fingerprint = %s AND group_key <> %s "
            "ORDER BY detected_at DESC, incident_id LIMIT 1",
            (fingerprint, group_key),
        ).fetchone()
        return row[0] if row else None

    def add_analysis(self, analysis: GroupAnalysis) -> None:
        self._connection.execute(
            """
            INSERT INTO alert_analysis (analysis_id, group_key, mode, kind, trigger_alert_key, worker, attempt,
                member_count, judged_count, primary_candidate, processing_ms, started_at, finished_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                analysis.analysis_id,
                analysis.group_key,
                analysis.mode.value,
                analysis.kind.value,
                analysis.trigger_alert_key,
                analysis.worker,
                analysis.attempt,
                analysis.member_count,
                analysis.judged_count,
                analysis.primary_candidate,
                analysis.processing_ms,
                analysis.started_at,
                analysis.finished_at,
            ),
        )

    def add_incident(self, incident: AlertIncident) -> UUID:
        row = self._connection.execute(
            """
            INSERT INTO alert_incident (incident_id, group_key, fingerprint, analysis_id, detected_at, repeat_of)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (group_key, fingerprint) DO NOTHING
            RETURNING incident_id
            """,
            (
                incident.incident_id,
                incident.group_key,
                incident.fingerprint,
                incident.analysis_id,
                incident.detected_at,
                incident.repeat_of,
            ),
        ).fetchone()
        if row is not None:
            return row[0]
        existing = self._connection.execute(
            "SELECT incident_id FROM alert_incident WHERE group_key = %s AND fingerprint = %s",
            (incident.group_key, incident.fingerprint),
        ).fetchone()
        assert existing is not None
        return existing[0]

    def add_judgments(self, judgments: Sequence[AlertJudgment], keep_existing: bool) -> int:
        if not judgments:
            return 0
        conflict = " ON CONFLICT (alert_key) DO NOTHING" if keep_existing else ""
        with self._connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO alert_judgment (alert_key, analysis_id, fingerprint, decision, incident_id, "
                f"root_cause, judged_at) VALUES (%s, %s, %s, %s, %s, %s, %s){conflict}",
                [
                    (
                        judgment.alert_key,
                        judgment.analysis_id,
                        judgment.fingerprint,
                        judgment.decision.value,
                        judgment.incident_id,
                        judgment.root_cause,
                        judgment.judged_at,
                    )
                    for judgment in judgments
                ],
            )
            return cursor.rowcount

    def fail_write(self) -> None:
        """장애 주입: 현재 트랜잭션에서 DB 측 오류 발생 (statement timeout → QueryCanceled, 트랜잭션 중단)."""
        self._connection.execute("SET LOCAL statement_timeout = '1ms'")
        self._connection.execute("SELECT pg_sleep(0.05)")


def _alert_row(alert: Alert, group_key: str, received_at: datetime) -> tuple[object, ...]:
    return (
        alert.alert_key,
        group_key,
        alert.event.event_id,
        alert.fingerprint,
        alert.occurred_at,
        alert.first_sent_at,
        received_at,
    )


def _event(row: Sequence[Any]) -> Event:
    (
        event_id,
        run_id,
        source,
        observed_at,
        service,
        message,
        level,
        logger,
        error_code,
        category,
        trace_id,
        exception_class,
        http_status,
    ) = row
    return Event(
        event_id=event_id,
        run_id=run_id,
        source=source,
        observed_at=observed_at,
        service=service,
        message=message,
        level=level,
        logger=logger,
        error_code=error_code,
        category=ErrorCategory(category) if category else None,
        trace_id=trace_id,
        exception_class=exception_class,
        http_status=http_status,
    )
