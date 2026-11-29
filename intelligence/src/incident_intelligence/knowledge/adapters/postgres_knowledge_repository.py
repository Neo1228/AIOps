"""지식 저장소 (PostgreSQL `knowledge_item`·`knowledge_source`·`knowledge_review`, V0010).

서명 유사도는 도메인 `similarity`와 같은 규칙을 SQL 배열 연산으로 계산: 오류 유형 같음 + 연산 단어 공유(`&&`),
점수 = 연산 단어 Jaccard + 지문 단어 Jaccard. 검토 전이는 조건부 UPDATE(현재 상태·버전) + 기록 INSERT 한 트랜잭션.
"""

from collections import defaultdict
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from incident_intelligence.knowledge.domain.knowledge import (
    IncidentSignature,
    KnowledgeEntry,
    KnowledgeKind,
    KnowledgeReview,
    KnowledgeStatus,
    SourceInvestigation,
)

COLUMNS = (
    "knowledge_id, kind, key, version, status, fingerprint, candidate_service, operation, error_type, content, "
    "created_at, updated_at"
)
SOURCE_COLUMNS = (
    "knowledge_id, investigation_id, run_id, incident_id, incident_started_at, label, root_cause_service"
)


def _jaccard_sql(column: str, parameter: str) -> str:
    return (
        f"COALESCE((SELECT count(*) FROM (SELECT unnest({column}) INTERSECT SELECT unnest(%({parameter})s::text[])) i)"
        f"::float / NULLIF((SELECT count(*) FROM (SELECT unnest({column}) UNION SELECT unnest(%({parameter})s::text[]))"
        " u), 0), 0)"
    )


SIMILAR_SQL = f"""
WITH latest AS (
    SELECT DISTINCT ON (kind, key) {COLUMNS}, fingerprint_tokens, operation_tokens
    FROM knowledge_item
    WHERE status = 'APPROVED' AND kind = ANY(%(kinds)s)
    ORDER BY kind, key, version DESC
), scored AS (
    SELECT {COLUMNS}, {_jaccard_sql("operation_tokens", "operation")} + {_jaccard_sql("fingerprint_tokens", "fingerprint")}
        AS score
    FROM latest
    WHERE error_type = %(error_type)s AND operation_tokens && %(operation)s::text[]
), ranked AS (
    SELECT scored.*, row_number() OVER (
        PARTITION BY kind ORDER BY round(score::numeric, 6) DESC, created_at DESC, knowledge_id
    ) AS rank
    FROM scored
)
SELECT {COLUMNS}, score FROM ranked WHERE rank <= %(limit)s
ORDER BY kind, round(score::numeric, 6) DESC, created_at DESC, knowledge_id
"""


class PostgresKnowledgeRepository:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def versions(self, kind: KnowledgeKind, key: str) -> list[KnowledgeEntry]:
        return self._items(
            f"SELECT {COLUMNS} FROM knowledge_item WHERE kind = %s AND key = %s ORDER BY version DESC",
            (kind.value, key),
        )

    def add(self, item: KnowledgeEntry) -> None:
        signature = item.signature
        with self._connection.transaction():
            self._connection.execute(
                f"""
                INSERT INTO knowledge_item ({COLUMNS}, fingerprint_tokens, operation_tokens, content_hash)
                VALUES ({", ".join(["%s"] * 15)})
                """,
                (
                    item.knowledge_id,
                    item.kind.value,
                    item.key,
                    item.version,
                    item.status.value,
                    signature.fingerprint,
                    signature.service,
                    signature.operation,
                    signature.error_type,
                    Jsonb(dict(item.content)),
                    item.created_at,
                    item.updated_at,
                    list(signature.fingerprint_tokens),
                    list(signature.operation_tokens),
                    item.content_hash,
                ),
            )
            for source in item.sources:
                self.add_source(item.knowledge_id, source)

    def add_source(self, knowledge_id: UUID, source: SourceInvestigation) -> bool:
        cursor = self._connection.execute(
            f"INSERT INTO knowledge_source ({SOURCE_COLUMNS}) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (
                knowledge_id,
                source.investigation_id,
                source.run_id,
                source.incident_id,
                source.incident_started_at,
                source.label,
                source.root_cause_service,
            ),
        )
        return cursor.rowcount == 1

    def get(self, knowledge_id: UUID) -> KnowledgeEntry | None:
        items = self._items(f"SELECT {COLUMNS} FROM knowledge_item WHERE knowledge_id = %s", (knowledge_id,))
        return items[0] if items else None

    def list_items(
        self, status: KnowledgeStatus | None = None, kind: KnowledgeKind | None = None
    ) -> list[KnowledgeEntry]:
        return self._items(
            f"""
            SELECT {COLUMNS} FROM knowledge_item
            WHERE (%(status)s::text IS NULL OR status = %(status)s) AND (%(kind)s::text IS NULL OR kind = %(kind)s)
            ORDER BY kind, key, version
            """,
            {"status": status.value if status else None, "kind": kind.value if kind else None},
        )

    def review(self, review: KnowledgeReview) -> bool:
        with self._connection.transaction():
            cursor = self._connection.execute(
                """
                UPDATE knowledge_item SET status = %s, updated_at = %s
                WHERE knowledge_id = %s AND status = %s AND version = %s
                """,
                (
                    review.to_status.value,
                    review.reviewed_at,
                    review.knowledge_id,
                    review.from_status.value,
                    review.version,
                ),
            )
            if cursor.rowcount != 1:
                return False
            self._connection.execute(
                """
                INSERT INTO knowledge_review
                    (knowledge_id, version, from_status, to_status, reviewer, reason, reviewed_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    review.knowledge_id,
                    review.version,
                    review.from_status.value,
                    review.to_status.value,
                    review.reviewer,
                    review.reason,
                    review.reviewed_at,
                ),
            )
        return True

    def list_reviews(self, knowledge_id: UUID) -> list[KnowledgeReview]:
        rows = self._connection.execute(
            """
            SELECT knowledge_id, version, from_status, to_status, reviewer, reason, reviewed_at
            FROM knowledge_review WHERE knowledge_id = %s ORDER BY id
            """,
            (knowledge_id,),
        ).fetchall()
        return [
            KnowledgeReview(
                row[0], row[1], KnowledgeStatus(row[2]), KnowledgeStatus(row[3]), row[4], row[5], row[6]
            )
            for row in rows
        ]

    def find_similar(
        self, signature: IncidentSignature, kinds: Sequence[KnowledgeKind], limit_per_kind: int
    ) -> list[tuple[KnowledgeEntry, float]]:
        rows = self._connection.execute(
            SIMILAR_SQL,
            {
                "kinds": [kind.value for kind in kinds],
                "error_type": signature.error_type,
                "operation": list(signature.operation_tokens),
                "fingerprint": list(signature.fingerprint_tokens),
                "limit": limit_per_kind,
            },
        ).fetchall()
        sources = self._sources([row[0] for row in rows])
        return [(_item(row[:-1], sources[row[0]]), round(float(row[-1]), 6)) for row in rows]

    def _items(self, query: str, params: Any) -> list[KnowledgeEntry]:
        rows = self._connection.execute(query, params).fetchall()
        sources = self._sources([row[0] for row in rows])
        return [_item(row, sources[row[0]]) for row in rows]

    def _sources(self, knowledge_ids: list[UUID]) -> dict[UUID, list[SourceInvestigation]]:
        found: dict[UUID, list[SourceInvestigation]] = defaultdict(list)
        if not knowledge_ids:
            return found
        rows = self._connection.execute(
            f"""
            SELECT {SOURCE_COLUMNS} FROM knowledge_source WHERE knowledge_id = ANY(%s)
            ORDER BY incident_started_at, investigation_id
            """,
            (knowledge_ids,),
        ).fetchall()
        for row in rows:
            found[row[0]].append(SourceInvestigation(*row[1:]))
        return found


def _item(row: tuple[Any, ...], sources: list[SourceInvestigation]) -> KnowledgeEntry:
    (
        knowledge_id,
        kind,
        key,
        version,
        status,
        fingerprint,
        candidate_service,
        operation,
        error_type,
        content,
        created_at,
        updated_at,
    ) = row
    return KnowledgeEntry(
        knowledge_id=knowledge_id,
        kind=KnowledgeKind(kind),
        key=key,
        version=version,
        status=KnowledgeStatus(status),
        signature=IncidentSignature(fingerprint, candidate_service, operation, error_type),
        content=content,
        sources=tuple(sources),
        created_at=created_at,
        updated_at=updated_at,
    )
