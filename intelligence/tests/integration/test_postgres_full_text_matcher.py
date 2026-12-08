"""V0005: Incident 문서 전문 검색(tsvector + ts_rank_cd)과 a4 판정 저장."""

import io
import json
from datetime import timedelta
from uuid import uuid4

import pytest
from factories import T0, ingest_fixture_runs, make_run

from incident_intelligence.correlation.adapters.postgres_incident_repository import PostgresIncidentRepository
from incident_intelligence.correlation.adapters.postgres_judgment_repository import PostgresJudgmentRepository
from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.application.export_judgments import export_judgments
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident import Incident, IncidentStatus
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.retrieval.adapters.postgres_exact_fingerprint_incident_matcher import (
    PostgresExactFingerprintIncidentMatcher,
)
from incident_intelligence.retrieval.adapters.postgres_full_text_incident_matcher import (
    PostgresFullTextIncidentMatcher,
)

pytestmark = pytest.mark.integration


def _resolved(connection, run_id: str, offset: int, document: str) -> Incident:
    PostgresEventRepository(connection).save_run(make_run(run_id, offset))
    incident = Incident.detect(uuid4(), FingerprintMethod.A4, "f", run_id, T0 + timedelta(minutes=offset))
    incidents = PostgresIncidentRepository(connection)
    incidents.add(incident, "test")
    PostgresFullTextIncidentMatcher(connection).index(incident, document)
    incident.resolve(T0 + timedelta(minutes=offset + 1))
    incidents.record_transition(incident, IncidentStatus.DETECTED, "test", incident.resolved_at)
    return incident


def test_find_most_similar_ranks_resolved_documents_and_skips_open_or_unrelated(connection):
    pool = _resolved(
        connection, "r-1", 0, "svc_usage_service hikari pool connection timeout\nsvc_chat_api outcome"
    )
    _resolved(connection, "r-2", 5, "svc_llm_gateway provider read timeout\nsvc_chat_api outcome")
    _resolved(connection, "r-3", 10, "svc_tool_runtime unrelated words")
    _resolved(connection, "r-5", 15, "svc_chat_api outcome")  # 일반 단어만 있는 짧은 최근 문서
    matcher = PostgresFullTextIncidentMatcher(connection)
    PostgresEventRepository(connection).save_run(make_run("r-4", 20))
    open_incident = Incident.detect(uuid4(), FingerprintMethod.A4, "f", "r-4", T0 + timedelta(minutes=20))
    PostgresIncidentRepository(connection).add(open_incident, "test")
    matcher.index(open_incident, "alpha hikari pool")

    match = matcher.find_most_similar(
        FingerprintMethod.A4,
        "svc_usage_service hikari pool connection timeout it's \\ x\nsvc_chat_api outcome",
    )

    assert match is not None
    assert match.incident.incident_id == pool.incident_id
    assert 0 < match.score < 1
    assert matcher.find_most_similar(FingerprintMethod.A4, "nothing shared") is None
    assert matcher.find_most_similar(FingerprintMethod.A4, "") is None
    assert matcher.find_most_similar(FingerprintMethod.A2, "svc_usage_service hikari") is None


def test_find_similar_returns_top_k_with_time_and_run_filters(connection):
    first = _resolved(connection, "r-a", 0, "alpha hikari pool")
    second = _resolved(connection, "r-b", 5, "alpha hikari pool")
    third = _resolved(connection, "r-c", 10, "alpha hikari pool")
    matcher = PostgresFullTextIncidentMatcher(connection)
    document = "alpha hikari pool"

    assert len(matcher.find_similar(FingerprintMethod.A4, document, limit=2)) == 2

    before_third = matcher.find_similar(
        FingerprintMethod.A4, document, limit=5, before=third.resolved_at, exclude_run="r-a"
    )
    assert [match.incident.run_id for match in before_third] == ["r-b"]
    assert matcher.find_similar(FingerprintMethod.A4, "   ") == []
    assert first.incident_id != second.incident_id


def _search_env(schema: str, monkeypatch) -> None:
    from psycopg.conninfo import make_conninfo

    from incident_intelligence.persistence.database import database_url

    monkeypatch.setenv(
        "INTELLIGENCE_DATABASE_URL", make_conninfo(database_url(), options=f"-c search_path={schema}")
    )


def _set_embedding(connection, incident_id, vector: list[float]) -> None:
    connection.execute(
        "UPDATE incident_document SET embedding = %s::public.vector WHERE incident_id = %s",
        (vector, incident_id),
    )


def _run_search(args: list[str], out) -> int:
    from incident_intelligence.cli import main

    return main(["search-pg", *args], stdout=out)


def test_search_hybrid_merges_vector_hits_without_ollama(connection, schema, monkeypatch):
    from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding

    text_hit = _resolved(connection, "r-h1", 0, "alpha hikari pool")
    vector_hit = _resolved(connection, "r-h2", 5, "zulu beta gamma")
    query_vector = [1.0] + [0.0] * 767
    monkeypatch.setattr(OllamaEmbedding, "embed", lambda self, text: query_vector)
    _set_embedding(connection, text_hit.incident_id, [0.0, 1.0] + [0.0] * 766)
    _set_embedding(connection, vector_hit.incident_id, query_vector)
    _search_env(schema, monkeypatch)

    hybrid = io.StringIO()
    assert _run_search(["--text", "alpha hikari pool", "--k", "10", "--matcher", "hybrid"], hybrid) == 0
    hybrid_ids = [json.loads(line)["incident_id"] for line in hybrid.getvalue().splitlines() if line.strip()]

    fulltext = io.StringIO()
    assert _run_search(["--text", "alpha hikari pool", "--k", "10"], fulltext) == 0
    fulltext_ids = [
        json.loads(line)["incident_id"] for line in fulltext.getvalue().splitlines() if line.strip()
    ]

    assert str(text_hit.incident_id) in hybrid_ids
    assert str(vector_hit.incident_id) in hybrid_ids  # 전문 검색에 없는 후보를 벡터가 보완
    assert str(vector_hit.incident_id) not in fulltext_ids


def test_search_vector_returns_embedding_nearest_first(connection, schema, monkeypatch):
    from incident_intelligence.retrieval.adapters.ollama_embedding import OllamaEmbedding

    text_hit = _resolved(connection, "r-v1", 0, "alpha hikari pool")
    vector_hit = _resolved(connection, "r-v2", 5, "zulu beta gamma")
    query_vector = [1.0] + [0.0] * 767
    monkeypatch.setattr(OllamaEmbedding, "embed", lambda self, text: query_vector)
    _set_embedding(connection, text_hit.incident_id, [0.0, 1.0] + [0.0] * 766)
    _set_embedding(connection, vector_hit.incident_id, query_vector)
    _search_env(schema, monkeypatch)

    out = io.StringIO()
    assert _run_search(["--text", "alpha hikari pool", "--k", "10", "--matcher", "vector"], out) == 0
    ids = [json.loads(line)["incident_id"] for line in out.getvalue().splitlines() if line.strip()]
    assert ids[0] == str(vector_hit.incident_id)


def test_search_hybrid_falls_back_when_embeddings_absent(connection, schema, monkeypatch):
    hit = _resolved(connection, "r-n1", 0, "alpha hikari pool")
    _resolved(connection, "r-n2", 5, "zulu beta gamma")
    _search_env(schema, monkeypatch)

    out = io.StringIO()
    assert _run_search(["--text", "alpha hikari pool", "--k", "10", "--matcher", "hybrid"], out) == 0
    ids = [json.loads(line)["incident_id"] for line in out.getvalue().splitlines() if line.strip()]
    assert ids == [str(hit.incident_id)]  # 임베딩 NULL = 벡터 후보 0, 전문 검색과 동일


def test_search_hybrid_falls_back_without_embedding_column(connection, schema, monkeypatch, capsys):
    hit = _resolved(connection, "r-c1", 0, "alpha hikari pool")
    _resolved(connection, "r-c2", 5, "zulu beta gamma")
    connection.execute("ALTER TABLE incident_document DROP COLUMN embedding")
    _search_env(schema, monkeypatch)

    out = io.StringIO()
    assert _run_search(["--text", "alpha hikari pool", "--k", "10", "--matcher", "hybrid"], out) == 0
    ids = [json.loads(line)["incident_id"] for line in out.getvalue().splitlines() if line.strip()]
    assert ids == [str(hit.incident_id)]
    assert "전문 검색으로 대체" in capsys.readouterr().err


def test_search_cli_prints_top_k_for_text(connection, schema, monkeypatch):
    from psycopg.conninfo import make_conninfo

    from incident_intelligence.cli import main
    from incident_intelligence.persistence.database import database_url

    first = _resolved(connection, "r-search", 0, "alpha hikari pool")
    _resolved(connection, "r-other", 5, "svc_llm_gateway provider read timeout")
    monkeypatch.setenv(
        "INTELLIGENCE_DATABASE_URL", make_conninfo(database_url(), options=f"-c search_path={schema}")
    )
    out = io.StringIO()

    assert main(["search", "--text", "alpha hikari pool", "--k", "1"], stdout=out) == 0

    rows = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert [row["incident_id"] for row in rows] == [str(first.incident_id)]
    assert rows[0]["run_id"] == "r-search" and rows[0]["score"] > 0


def test_classify_a4_with_postgres_stores_documents_and_match_scores(connection):
    ingest_fixture_runs(PostgresEventRepository(connection))
    use_case = ClassifyEvents(
        events=PostgresEventRepository(connection),
        incidents=PostgresIncidentRepository(connection),
        matcher=PostgresExactFingerprintIncidentMatcher(connection),
        judgments=PostgresJudgmentRepository(connection),
        transaction=connection.transaction,
        text_matcher=PostgresFullTextIncidentMatcher(connection),
        text_min_score=0.0,
    )

    use_case.execute(FingerprintMethod.A4)

    records = export_judgments(PostgresJudgmentRepository(connection), FingerprintMethod.A4)
    creating = [record for record in records if record["decision"] in ("NEW", "REPEAT")]
    assert creating and all("match_score" in record for record in records)
    assert all(
        record["match_score"] is None for record in records if record["decision"] not in ("NEW", "REPEAT")
    )
    repeats = [record for record in creating if record["decision"] == "REPEAT"]
    assert repeats and all(record["match_score"] > 0 for record in repeats)
    documents = connection.execute("SELECT count(*) FROM incident_document").fetchone()
    assert documents == (len(creating),)
    use_case.reset(FingerprintMethod.A4)
    assert connection.execute("SELECT count(*) FROM incident_document").fetchone() == (0,)
