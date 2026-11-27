from typing import Any
from uuid import UUID

import psycopg

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.review.domain.review import Review, ReviewOutcome

REVIEW_COLUMNS = "v.review_id, v.judgment_id, v.outcome, v.reason, v.reviewer, v.started_at, v.ended_at"


class PostgresReviewRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def add(self, review: Review) -> None:
        self._connection.execute(
            """
            INSERT INTO review (review_id, judgment_id, outcome, reason, reviewer, started_at, ended_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                review.review_id,
                review.judgment_id,
                review.outcome.value,
                review.reason,
                review.reviewer,
                review.started_at,
                review.ended_at,
            ),
        )

    def find_by_judgment(self, judgment_id: UUID) -> Review | None:
        row = self._connection.execute(
            f"SELECT {REVIEW_COLUMNS} FROM review v WHERE v.judgment_id = %s", (judgment_id,)
        ).fetchone()
        return review_of_row(row) if row else None

    def list_by_method(self, method: FingerprintMethod) -> list[Review]:
        rows = self._connection.execute(
            f"SELECT {REVIEW_COLUMNS} FROM review v JOIN judgment j ON j.judgment_id = v.judgment_id "
            "WHERE j.method = %s ORDER BY v.started_at",
            (method.value,),
        ).fetchall()
        return [review_of_row(row) for row in rows]


def review_of_row(row: tuple[Any, ...]) -> Review:
    review_id, judgment_id, outcome, reason, reviewer, started_at, ended_at = row
    return Review(review_id, judgment_id, ReviewOutcome(outcome), reason, reviewer, started_at, ended_at)
