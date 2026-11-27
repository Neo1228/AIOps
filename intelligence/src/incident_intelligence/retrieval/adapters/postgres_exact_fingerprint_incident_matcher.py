"""A3 최저 단계: PostgreSQL 지문 정확 일치 검색 (tech-adoption.md 검색 L0)."""

import psycopg

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus


class PostgresExactFingerprintIncidentMatcher:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def find_past_incident(self, method: FingerprintMethod, fingerprint: str) -> Incident | None:
        row = self._connection.execute(
            """
            SELECT incident_id, method, fingerprint, run_id, status, detected_at, resolved_at, repeat_of
            FROM incident
            WHERE method = %s AND fingerprint = %s AND status = %s
            ORDER BY resolved_at DESC, detected_at DESC
            LIMIT 1
            """,
            (method.value, fingerprint, IncidentStatus.RESOLVED.value),
        ).fetchone()
        if row is None:
            return None
        incident_id, method_value, value, run_id, status, detected_at, resolved_at, repeat_of = row
        return Incident(
            incident_id=incident_id,
            method=FingerprintMethod(method_value),
            fingerprint=value,
            run_id=run_id,
            status=IncidentStatus(status),
            detected_at=detected_at,
            resolved_at=resolved_at,
            repeat_of=repeat_of,
        )
