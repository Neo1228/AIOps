"""과거 Incident 전문 검색 (A4, PostgreSQL `tsvector` + `ts_rank_cd`). 새 인프라·의존성 없음.

| 항목 | 규칙 |
| --- | --- |
| 질의 | 문서 고유 단어 OR 결합(`'단어' | '단어' …`), 구성 `simple`(어간 추출·불용어 없음) |
| 점수 | sqrt(ts_rank_cd(과거 문서, 현재 질의, 2) × ts_rank_cd(현재 문서, 과거 질의, 2)) |
| 정규화 2 | 문서 길이로 나눔: 긴 문서(로그 줄이 많은 Incident)의 단순 출현 수 우위 제거 |
| 양방향 기하 평균 | 한 방향만 쓰면 일반 단어만 있는 짧은 문서가 모든 질의에 높은 점수 → 서로 포함 정도로 대칭화 |
| 동점 | 최근 종료 Incident 우선 |

<https://www.postgresql.org/docs/current/textsearch-controls.html#TEXTSEARCH-RANKING>.
학습 분리 비교(정규화 0·1·2·4·8·16·32, 한 방향·양방향)와 임계값 근거: intelligence/README.md.
"""

import psycopg

from incident_intelligence.correlation.application.ports import TextMatch
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus

TEXT_SEARCH_CONFIG = "simple"
RANK_NORMALIZATION = 2

# 문서 → 고유 단어 OR tsquery. 단어마다 작은따옴표 인용, 내부 역슬래시·작은따옴표 이스케이프 (tsquery 인용 규칙)
TERMS_QUERY = (
    f"(SELECT to_tsquery('{TEXT_SEARCH_CONFIG}', string_agg("
    r"'''' || replace(replace(lexeme, '\', '\\'), '''', '''''') || '''', ' | '))"
    f" FROM unnest(tsvector_to_array(to_tsvector('{TEXT_SEARCH_CONFIG}', %(document)s))) AS lexeme)"
)

INDEX = (
    "INSERT INTO incident_document (incident_id, document, document_query) "
    f"VALUES (%(incident_id)s, %(document)s, {TERMS_QUERY})"
)

FIND_MOST_SIMILAR = f"""
WITH current AS (
    SELECT to_tsvector('{TEXT_SEARCH_CONFIG}', %(document)s) AS vector, {TERMS_QUERY} AS query
)
SELECT i.incident_id, i.method, i.fingerprint, i.run_id, i.status, i.detected_at, i.resolved_at, i.repeat_of,
       sqrt(ts_rank_cd(d.document_vector, current.query, {RANK_NORMALIZATION})
            * ts_rank_cd(current.vector, d.document_query, {RANK_NORMALIZATION})) AS score
FROM incident i
JOIN incident_document d ON d.incident_id = i.incident_id
CROSS JOIN current
WHERE i.method = %(method)s AND i.status = 'RESOLVED' AND d.document_vector @@ current.query
ORDER BY score DESC, i.resolved_at DESC, i.detected_at DESC, i.incident_id
LIMIT 1
"""


class PostgresFullTextIncidentMatcher:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def index(self, incident: Incident, document: str) -> None:
        self._connection.execute(INDEX, {"incident_id": incident.incident_id, "document": document})

    def find_most_similar(self, method: FingerprintMethod, document: str) -> TextMatch | None:
        row = self._connection.execute(
            FIND_MOST_SIMILAR, {"document": document, "method": method.value}
        ).fetchone()
        if row is None:
            return None
        incident_id, method_value, fingerprint, run_id, status, detected_at, resolved_at, repeat_of, score = (
            row
        )
        incident = Incident(
            incident_id,
            FingerprintMethod(method_value),
            fingerprint,
            run_id,
            IncidentStatus(status),
            detected_at,
            resolved_at,
            repeat_of,
        )
        return TextMatch(incident, float(score))
