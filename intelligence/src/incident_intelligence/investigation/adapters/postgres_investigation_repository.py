"""Investigation 저장소 (PostgreSQL `investigation`·`investigation_step`·`investigation_status_history`, V0007).

상태 전이는 조건부 UPDATE(현재 상태·lease 소유자·만료 시각)와 이력 INSERT를 한 트랜잭션으로 적용.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.investigation.domain.investigation import (
    Investigation,
    InvestigationMode,
    InvestigationStatus,
    InvestigationStep,
    Lease,
    StatusTransition,
    StepKind,
    StepOutcome,
)

COLUMNS = (
    "investigation_id, incident_id, run_id, incident_started_at, mode, label, status, attempt, lease_owner, "
    "lease_expires_at, fault_profile, settings, decision, created_at, updated_at"
)
STEP_COLUMNS = (
    "investigation_id, attempt, seq, kind, tool, input, outcome, error, output, duration_ms, llm_tokens, "
    "recorded_at"
)


class PostgresInvestigationRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def add(self, investigation: Investigation) -> None:
        lease = investigation.lease
        with self._connection.transaction():
            self._connection.execute(
                f"INSERT INTO investigation ({COLUMNS}) VALUES ({', '.join(['%s'] * 15)})",
                (
                    investigation.investigation_id,
                    investigation.incident_id,
                    investigation.run_id,
                    investigation.incident_started_at,
                    investigation.mode.value,
                    investigation.label,
                    investigation.status.value,
                    investigation.attempt,
                    lease.owner if lease else None,
                    lease.expires_at if lease else None,
                    Jsonb(dict(investigation.fault_profile)) if investigation.fault_profile else None,
                    Jsonb(dict(investigation.settings)),
                    Jsonb(dict(investigation.decision)) if investigation.decision else None,
                    investigation.created_at,
                    investigation.updated_at,
                ),
            )
            self._history(
                investigation.investigation_id,
                None,
                investigation.status,
                "created",
                investigation.created_at,
            )

    def get(self, investigation_id: UUID) -> Investigation | None:
        row = self._connection.execute(
            f"SELECT {COLUMNS} FROM investigation WHERE investigation_id = %s", (investigation_id,)
        ).fetchone()
        return _investigation(row) if row else None

    def acquire(
        self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta
    ) -> Investigation | None:
        with self._connection.transaction():
            row = self._connection.execute(
                f"""
                UPDATE investigation
                SET status = 'RUNNING', attempt = attempt + 1, lease_owner = %s, lease_expires_at = %s,
                    updated_at = %s
                WHERE investigation_id = %s AND status = 'PENDING'
                RETURNING {COLUMNS}
                """,
                (owner, now + ttl, now, investigation_id),
            ).fetchone()
            if row is None:
                return None
            investigation = _investigation(row)
            self._history(
                investigation_id,
                InvestigationStatus.PENDING,
                InvestigationStatus.RUNNING,
                f"lease acquired by {owner} (attempt {investigation.attempt})",
                now,
            )
        return investigation

    def renew(self, investigation_id: UUID, owner: str, now: datetime, ttl: timedelta) -> bool:
        cursor = self._connection.execute(
            """
            UPDATE investigation SET lease_expires_at = %s, updated_at = %s
            WHERE investigation_id = %s AND status = 'RUNNING' AND lease_owner = %s AND lease_expires_at > %s
            """,
            (now + ttl, now, investigation_id, owner, now),
        )
        return cursor.rowcount == 1

    def finish(
        self,
        investigation_id: UUID,
        owner: str,
        status: InvestigationStatus,
        decision: Mapping[str, Any],
        now: datetime,
    ) -> bool:
        if not status.is_terminal:
            raise ValueError(f"{status}는 종료 상태 아님")
        with self._connection.transaction():
            cursor = self._connection.execute(
                """
                UPDATE investigation
                SET status = %s, decision = %s, lease_owner = NULL, lease_expires_at = NULL, updated_at = %s
                WHERE investigation_id = %s AND status = 'RUNNING' AND lease_owner = %s AND lease_expires_at > %s
                """,
                (status.value, Jsonb(dict(decision)), now, investigation_id, owner, now),
            )
            if cursor.rowcount != 1:
                return False
            self._history(
                investigation_id,
                InvestigationStatus.RUNNING,
                status,
                str(decision.get("reason") or "decided"),
                now,
            )
        return True

    def release_expired(self, now: datetime) -> list[UUID]:
        with self._connection.transaction():
            rows = self._connection.execute(
                """
                UPDATE investigation
                SET status = 'PENDING', lease_owner = NULL, lease_expires_at = NULL, updated_at = %s
                WHERE status = 'RUNNING' AND lease_expires_at <= %s
                RETURNING investigation_id
                """,
                (now, now),
            ).fetchall()
            released = sorted((row[0] for row in rows), key=str)
            for investigation_id in released:
                self._history(
                    investigation_id,
                    InvestigationStatus.RUNNING,
                    InvestigationStatus.PENDING,
                    "lease expired (recovered)",
                    now,
                )
        return released

    def add_step(self, step: InvestigationStep) -> None:
        self._connection.execute(
            f"INSERT INTO investigation_step ({STEP_COLUMNS}) VALUES ({', '.join(['%s'] * 12)})",
            (
                step.investigation_id,
                step.attempt,
                step.seq,
                step.kind.value,
                step.tool,
                Jsonb(dict(step.input)),
                step.outcome.value,
                step.error,
                Jsonb(step.output) if step.output is not None else None,
                step.duration_ms,
                step.llm_tokens,
                step.recorded_at,
            ),
        )

    def list_steps(self, investigation_id: UUID) -> list[InvestigationStep]:
        rows = self._connection.execute(
            f"SELECT {STEP_COLUMNS} FROM investigation_step WHERE investigation_id = %s ORDER BY attempt, seq",
            (investigation_id,),
        ).fetchall()
        return [_step(row) for row in rows]

    def list_transitions(self, investigation_id: UUID) -> list[StatusTransition]:
        rows = self._connection.execute(
            """
            SELECT investigation_id, from_status, to_status, reason, occurred_at
            FROM investigation_status_history WHERE investigation_id = %s ORDER BY id
            """,
            (investigation_id,),
        ).fetchall()
        return [
            StatusTransition(
                row[0],
                InvestigationStatus(row[1]) if row[1] else None,
                InvestigationStatus(row[2]),
                row[3],
                row[4],
            )
            for row in rows
        ]

    def list_pending(self, label: str | None = None) -> list[Investigation]:
        rows = self._connection.execute(
            f"SELECT {COLUMNS} FROM investigation WHERE status = 'PENDING' "
            "AND (%s::text IS NULL OR label = %s) ORDER BY created_at, investigation_id",
            (label, label),
        ).fetchall()
        return [_investigation(row) for row in rows]

    def list_investigations(self, label: str | None = None) -> list[Investigation]:
        if label is None:
            rows = self._connection.execute(
                f"SELECT {COLUMNS} FROM investigation ORDER BY created_at, investigation_id"
            ).fetchall()
        else:
            rows = self._connection.execute(
                f"SELECT {COLUMNS} FROM investigation WHERE label = %s ORDER BY created_at, investigation_id",
                (label,),
            ).fetchall()
        return [_investigation(row) for row in rows]

    def _history(
        self,
        investigation_id: UUID,
        from_status: InvestigationStatus | None,
        to_status: InvestigationStatus,
        reason: str,
        occurred_at: datetime,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO investigation_status_history (investigation_id, from_status, to_status, reason, occurred_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                investigation_id,
                from_status.value if from_status else None,
                to_status.value,
                reason,
                occurred_at,
            ),
        )


def _investigation(row: tuple[Any, ...]) -> Investigation:
    (
        investigation_id,
        incident_id,
        run_id,
        incident_started_at,
        mode,
        label,
        status,
        attempt,
        lease_owner,
        lease_expires_at,
        fault_profile,
        settings,
        decision,
        created_at,
        updated_at,
    ) = row
    return Investigation(
        investigation_id=investigation_id,
        incident_id=incident_id,
        run_id=run_id,
        incident_started_at=incident_started_at,
        mode=InvestigationMode(mode),
        label=label,
        status=InvestigationStatus(status),
        created_at=created_at,
        updated_at=updated_at,
        attempt=attempt,
        lease=Lease(lease_owner, lease_expires_at) if lease_owner else None,
        fault_profile=fault_profile,
        decision=decision,
        settings=settings or {},
    )


def _step(row: tuple[Any, ...]) -> InvestigationStep:
    (
        investigation_id,
        attempt,
        seq,
        kind,
        tool,
        input_,
        outcome,
        error,
        output,
        duration_ms,
        llm_tokens,
        recorded_at,
    ) = row
    return InvestigationStep(
        investigation_id=investigation_id,
        attempt=attempt,
        seq=seq,
        kind=StepKind(kind),
        outcome=StepOutcome(outcome),
        recorded_at=recorded_at,
        duration_ms=float(duration_ms),
        tool=tool,
        input=input_ or {},
        output=output,
        error=error,
        llm_tokens=llm_tokens,
    )
