from typing import Any

import psycopg

from incident_intelligence.ingestion.domain.event import ErrorCategory, Event, ObservationRun

EVENT_COLUMNS = (
    "event_id, run_id, source, observed_at, service, logger, level, error_code, category, message, "
    "trace_id, exception_class, http_status"
)


class PostgresEventRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def save_run(self, run: ObservationRun) -> None:
        self._connection.execute(
            """
            INSERT INTO observation_run (run_id, started_at, ended_at) VALUES (%s, %s, %s)
            ON CONFLICT (run_id) DO UPDATE SET started_at = EXCLUDED.started_at, ended_at = EXCLUDED.ended_at
            """,
            (run.run_id, run.started_at, run.ended_at),
        )

    def add_events(self, events: list[Event]) -> int:
        inserted = 0
        with self._connection.transaction(), self._connection.cursor() as cursor:
            for event in events:
                cursor.execute(
                    f"INSERT INTO event ({EVENT_COLUMNS}) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (run_id, source) DO NOTHING",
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
                inserted += cursor.rowcount
        return inserted

    def list_runs(self) -> list[ObservationRun]:
        rows = self._connection.execute(
            "SELECT run_id, started_at, ended_at FROM observation_run ORDER BY started_at, run_id"
        ).fetchall()
        return [ObservationRun(*row) for row in rows]

    def list_events(self, run_id: str) -> list[Event]:
        rows = self._connection.execute(
            f"SELECT {EVENT_COLUMNS} FROM event WHERE run_id = %s ORDER BY observed_at, source",
            (run_id,),
        ).fetchall()
        return [event_of_row(row) for row in rows]


def event_of_row(row: tuple[Any, ...]) -> Event:
    (
        event_id,
        run_id,
        source,
        observed_at,
        service,
        logger,
        level,
        error_code,
        category,
        message,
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
