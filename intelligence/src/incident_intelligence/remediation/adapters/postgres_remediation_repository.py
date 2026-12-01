"""조치·전이 감사 기록 저장소 (PostgreSQL `remediation`, `remediation_transition`, V0012)."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.triage_incidents import FAULT_HORIZON
from incident_intelligence.monitoring.domain.fault_correlation import Fault
from incident_intelligence.remediation.domain.policy import Confidence, Novelty
from incident_intelligence.remediation.domain.remediation import (
    Reason,
    Remediation,
    State,
    Target,
    Transition,
)
from incident_intelligence.remediation.domain.runbook import Level

COLUMNS = (
    "remediation_id, incident_id, signature, root_service, runbook, runbook_level, level, confidence, novelty,"
    " state, reason, targets, saved, proposed_at, approval_deadline, started_at, verify_deadline, finished_at,"
    " runbook_fingerprint"
)


class PostgresRemediationRepository:
    def __init__(
        self,
        connection: psycopg.Connection,
        clock: Callable[[], datetime] | None = None,
        horizon: timedelta = FAULT_HORIZON,
    ) -> None:
        self._connection = connection
        self._monitoring = PostgresMonitoringRepository(connection)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._horizon = horizon

    def transaction(self) -> AbstractContextManager[object]:
        return self._connection.transaction()

    def handed_off_faults(self) -> list[Fault]:
        snapshot = self._monitoring.triage_snapshot(self._clock() - self._horizon)
        candidates = [fault for fault in snapshot.faults if fault.action == "REMEDIATE"]
        if not candidates:
            return []
        planned = {
            row[0]
            for row in self._connection.execute(
                "SELECT incident_id FROM remediation WHERE incident_id = ANY(%s)",
                ([fault.incident_id for fault in candidates],),
            ).fetchall()
        }
        return [fault for fault in candidates if fault.incident_id not in planned]

    def add(self, remediation: Remediation, transitions: Sequence[Transition]) -> bool:
        cursor = self._connection.execute(
            f"INSERT INTO remediation ({COLUMNS}) VALUES ({', '.join(['%s'] * 19)}) "
            "ON CONFLICT (incident_id) DO NOTHING",
            _row(remediation),
        )
        if cursor.rowcount != 1:
            return False
        for transition in transitions:
            self._transition(transition)
        return True

    def update(self, remediation: Remediation, transition: Transition, expected: State) -> bool:
        cursor = self._connection.execute(
            "UPDATE remediation SET state = %s, reason = %s, approval_deadline = %s, started_at = %s,"
            " verify_deadline = %s, finished_at = %s, saved = %s WHERE remediation_id = %s AND state = %s",
            (
                remediation.state.value,
                remediation.reason.value,
                remediation.approval_deadline,
                remediation.started_at,
                remediation.verify_deadline,
                remediation.finished_at,
                Jsonb(dict(remediation.saved)),
                remediation.remediation_id,
                expected.value,
            ),
        )
        if cursor.rowcount != 1:
            return False
        self._transition(transition)
        return True

    def claim_start(self, remediation: Remediation) -> bool:
        cursor = self._connection.execute(
            "UPDATE remediation SET started_at = %s, verify_deadline = %s"
            " WHERE remediation_id = %s AND state = 'EXECUTING' AND started_at IS NULL",
            (remediation.started_at, remediation.verify_deadline, remediation.remediation_id),
        )
        return cursor.rowcount == 1

    def save_rollback_input(self, remediation_id: UUID, saved: Mapping[str, str]) -> None:
        self._connection.execute(
            "UPDATE remediation SET saved = %s WHERE remediation_id = %s",
            (Jsonb(dict(saved)), remediation_id),
        )

    def active(self) -> list[Remediation]:
        return [
            _remediation(row)
            for row in self._connection.execute(
                f"SELECT {COLUMNS} FROM remediation WHERE state IN ('AWAITING_APPROVAL', 'EXECUTING')"
                " ORDER BY proposed_at, remediation_id"
            ).fetchall()
        ]

    def get(self, remediation_id: UUID) -> Remediation | None:
        row = self._connection.execute(
            f"SELECT {COLUMNS} FROM remediation WHERE remediation_id = %s", (remediation_id,)
        ).fetchone()
        return _remediation(row) if row else None

    def signature_seen(self, signature: str, exclude_incident: UUID) -> bool:
        row = self._connection.execute(
            "SELECT EXISTS (SELECT 1 FROM remediation WHERE signature = %s AND incident_id <> %s)"
            " OR EXISTS (SELECT 1 FROM automation_decision WHERE stage = 'TRIAGE' AND signature = %s"
            " AND incident_id <> %s AND action IN ('PAGE', 'AUTO_CLOSE', 'REMEDIATE'))",
            (signature, exclude_incident, signature, exclude_incident),
        ).fetchone()
        return bool(row and row[0])

    def runbook_verified(self, name: str, signature: str, fingerprint: str) -> bool:
        row = self._connection.execute(
            "SELECT state, runbook_fingerprint FROM remediation WHERE runbook = %s AND signature = %s"
            " ORDER BY proposed_at DESC, remediation_id DESC LIMIT 1",
            (name, signature),
        ).fetchone()
        return bool(row and row[0] == "VERIFIED" and row[1] == fingerprint)

    def listing(self, state: str | None = None) -> list[Remediation]:
        query = f"SELECT {COLUMNS} FROM remediation"
        parameters: tuple[Any, ...] = ()
        if state:
            query += " WHERE state = %s"
            parameters = (state,)
        return [
            _remediation(row)
            for row in self._connection.execute(query + " ORDER BY proposed_at", parameters).fetchall()
        ]

    def export(self) -> dict[str, list[dict[str, Any]]]:
        """조치·전이 전체 (P8-03 측정 입력). 시각은 ISO 문자열."""
        return {
            "remediations": self._rows(f"SELECT {COLUMNS} FROM remediation ORDER BY proposed_at"),
            "transitions": self._rows(
                "SELECT id, remediation_id, from_state, to_state, actor, reason, detail, at"
                " FROM remediation_transition ORDER BY at, id"
            ),
        }

    def _rows(self, query: str) -> list[dict[str, Any]]:
        cursor = self._connection.execute(query)
        names = [column.name for column in cursor.description or ()]
        return [
            {name: _plain(value) for name, value in zip(names, row, strict=True)} for row in cursor.fetchall()
        ]

    def _transition(self, transition: Transition) -> None:
        self._connection.execute(
            "INSERT INTO remediation_transition (remediation_id, from_state, to_state, actor, reason, detail, at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                transition.remediation_id,
                transition.from_state.value if transition.from_state else None,
                transition.to_state.value,
                transition.actor,
                transition.reason.value,
                Jsonb(dict(transition.detail)),
                transition.at,
            ),
        )


def _row(remediation: Remediation) -> tuple[Any, ...]:
    return (
        remediation.remediation_id,
        remediation.incident_id,
        remediation.signature,
        remediation.root_service,
        remediation.runbook,
        int(remediation.runbook_level) if remediation.runbook_level is not None else None,
        int(remediation.level),
        remediation.confidence.value,
        remediation.novelty.value,
        remediation.state.value,
        remediation.reason.value,
        Jsonb([vars(target) for target in remediation.targets]),
        Jsonb(dict(remediation.saved)),
        remediation.proposed_at,
        remediation.approval_deadline,
        remediation.started_at,
        remediation.verify_deadline,
        remediation.finished_at,
        remediation.runbook_fingerprint,
    )


def _remediation(row: tuple[Any, ...]) -> Remediation:
    return Remediation(
        remediation_id=row[0],
        incident_id=row[1],
        signature=row[2],
        root_service=row[3],
        runbook=row[4],
        runbook_level=Level(row[5]) if row[5] is not None else None,
        level=Level(row[6]),
        confidence=Confidence(row[7]),
        novelty=Novelty(row[8]),
        state=State(row[9]),
        reason=Reason(row[10]),
        targets=tuple(Target(t["signal"], t["service"], float(t["threshold"])) for t in row[11]),
        saved=dict(row[12]),
        proposed_at=row[13],
        approval_deadline=row[14],
        started_at=row[15],
        verify_deadline=row[16],
        finished_at=row[17],
        runbook_fingerprint=row[18],
    )


def _plain(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
