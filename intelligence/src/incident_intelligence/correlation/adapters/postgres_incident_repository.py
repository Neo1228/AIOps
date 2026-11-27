from datetime import datetime

import psycopg

from incident_intelligence.correlation.application.incident_repository import ConcurrentStatusChangeError
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus


class PostgresIncidentRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def add(self, incident: Incident, reason: str) -> None:
        with self._connection.transaction():
            self._connection.execute(
                """
                INSERT INTO incident
                    (incident_id, method, fingerprint, run_id, status, detected_at, resolved_at, repeat_of)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    incident.incident_id,
                    incident.method.value,
                    incident.fingerprint,
                    incident.run_id,
                    incident.status.value,
                    incident.detected_at,
                    incident.resolved_at,
                    incident.repeat_of,
                ),
            )
            self._history(incident, None, reason, incident.detected_at)

    def record_transition(
        self, incident: Incident, from_status: IncidentStatus, reason: str, occurred_at: datetime
    ) -> None:
        with self._connection.transaction():
            updated = self._connection.execute(
                "UPDATE incident SET status = %s, resolved_at = %s WHERE incident_id = %s AND status = %s",
                (incident.status.value, incident.resolved_at, incident.incident_id, from_status.value),
            ).rowcount
            if updated == 0:
                raise ConcurrentStatusChangeError(
                    f"Incident {incident.incident_id}: {from_status} 상태 아님 (동시 변경)"
                )
            self._history(incident, from_status, reason, occurred_at)

    def delete_method(self, method: FingerprintMethod) -> int:
        return self._connection.execute("DELETE FROM incident WHERE method = %s", (method.value,)).rowcount

    def _history(
        self, incident: Incident, from_status: IncidentStatus | None, reason: str, occurred_at: datetime
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO incident_status_history (incident_id, from_status, to_status, reason, occurred_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                incident.incident_id,
                from_status.value if from_status else None,
                incident.status.value,
                reason,
                occurred_at,
            ),
        )
