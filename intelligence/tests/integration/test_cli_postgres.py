"""CLI 전체 흐름: 실제 PostgreSQL 임시 스키마 대상 migrate → ingest → classify → export → review."""

import io
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from factories import FIXTURE_RUNS
from otlp_fixtures import pool_timeout_trace, provider_latency_trace, write_traces
from psycopg.conninfo import make_conninfo

from incident_intelligence import cli
from incident_intelligence.persistence.database import DATABASE_URL_ENV, connect, database_url

pytestmark = pytest.mark.integration


@pytest.fixture
def scoped_url(schema, monkeypatch):
    """CLI 연결이 임시 스키마를 쓰도록 `INTELLIGENCE_DATABASE_URL`에 search_path 지정."""
    url = make_conninfo(database_url(), options=f"-c search_path={schema}")
    monkeypatch.setenv(DATABASE_URL_ENV, url)
    return url


MIGRATIONS_DIR = (
    Path(__file__).resolve().parents[2] / "src" / "incident_intelligence" / "persistence" / "migrations"
)


def run(argv: list[str], stdin: str = "") -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(argv, stdin=io.StringIO(stdin), stdout=out)
    return code, out.getvalue()


def test_cli_runs_full_flow_and_refuses_reset_after_review(scoped_url, schema, tmp_path, capsys):
    code, migrated = run(["migrate"])
    assert code == 0
    # 기대 목록 = 패키지에 포함된 마이그레이션 파일 (새 버전 추가 시 하드코딩 갱신 누락 방지)
    expected = sorted(
        (f"V{int(path.name[1:5])}" for path in MIGRATIONS_DIR.glob("V*.sql")), key=lambda v: int(v[1:])
    )
    assert [line.split()[1] for line in migrated.splitlines()] == expected
    assert run(["migrate"]) == (0, "")

    ingest_args = ["ingest", "--runs-dir", str(FIXTURE_RUNS), "--run-id", "r-fixture-a", "r-fixture-b"]
    assert run(ingest_args)[0] == 0
    assert run(["classify", "--method", "a2"]) == (
        0,
        "a2: runs=2 incidents=6 NEW=4 REPEAT=2 ATTACHED=4 IGNORED=1\n",
    )

    out = tmp_path / "a2.jsonl"
    assert run(["export", "--method", "a2", "--out", str(out)])[0] == 0
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    repeat = next(record for record in records if record["decision"] == "REPEAT")
    judgment_id = _judgment_id_of(schema, repeat["event_id"])

    code, decided = run(["review", "decide", judgment_id, "--reviewer", "oncall"], "confirmed\nsame cause\n")
    assert code == 0 and ": CONFIRMED duration_s=" in decided
    _, listed = run(["review", "list", "--method", "a2"])
    assert listed.splitlines()[-1] == "total=6 reviewed=1"

    assert run(["classify", "--method", "a2", "--reset"])[0] == 2
    assert "classify --reset 거부" in capsys.readouterr().err
    assert run(["review", "list", "--method", "a2", "--pending"])[1].splitlines()[-1] == "total=6 reviewed=1"


def _runs_with_traces(tmp_path):
    """고정 관측 run 복사 + trace 파일. r-fixture-a의 41fb… trace는 일부러 누락(근거 부재)."""
    runs = tmp_path / "runs"
    shutil.copytree(FIXTURE_RUNS, runs)
    write_traces(
        runs / "r-fixture-b" / "traces.jsonl.gz",
        provider_latency_trace(
            "0971d5eace0748ccf10549bde9f74173", datetime(2026, 11, 27, 13, 46, 37, 713000, UTC)
        )
        + pool_timeout_trace(
            "e69b0a83e6f93594d8cbbd7f4a0b050b", datetime(2026, 11, 27, 13, 46, 38, 713000, UTC)
        ),
    )
    write_traces(
        runs / "r-fixture-a" / "traces.jsonl.gz",
        provider_latency_trace(
            "172643c0726df957fb547d356d678f45", datetime(2026, 11, 27, 14, 1, 1, 442000, UTC)
        ),
    )
    return runs


def test_cli_classifies_a7_with_collected_evidence_and_exports_evidence_fields(
    scoped_url, schema, tmp_path, capsys
):
    runs = _runs_with_traces(tmp_path)
    assert run(["ingest", "--runs-dir", str(runs), "--run-id", "r-fixture-a", "r-fixture-b"])[0] == 0

    assert run(["classify", "--method", "a7"])[0] == 2
    assert "collect-evidence 선행 필요" in capsys.readouterr().err

    code, collected = run(
        ["collect-evidence", "--runs-dir", str(runs), "--run-id", "r-fixture-b", "r-fixture-a"]
    )
    assert code == 0
    assert collected.splitlines() == [
        "r-fixture-b: events=5 traces=2 TRACE=5 METRIC=0 NONE=0 time_matched=2 absence=-",
        "r-fixture-a: events=6 traces=1 TRACE=3 METRIC=0 NONE=3 time_matched=1 "
        "absence=edge_span_unmatched; no_metric_signal:2,trace_not_found; no_metric_signal:1",
    ]
    code, classified = run(["classify", "--method", "a7"])
    assert code == 0
    # r-fixture-b: 지연 trace 1개와 풀 timeout trace 1개(같은 등급·같은 지지) → 풀 trace Event 2건 근거 충돌 보류
    assert classified == "a7: runs=2 incidents=6 NEW=4 REPEAT=2 ATTACHED=0 IGNORED=1 DEFERRED=4\n"

    out = tmp_path / "a7.jsonl"
    assert run(["export", "--method", "a7", "--out", str(out)])[0] == 0
    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert {record["method"] for record in records} == {"a7"}
    traced = next(
        record
        for record in records
        if record["source"] == "load.jsonl:3" and record["run_id"] == "r-fixture-b"
    )
    assert traced["decision"] == "DEFERRED"
    assert traced["root_cause_candidate"] is None
    assert traced["evidence_ref"]["kind"] == "TRACE"
    assert traced["evidence_ref"]["trace_id"] == "e69b0a83e6f93594d8cbbd7f4a0b050b"
    with connect(schema=schema) as connection:
        row = connection.execute(
            "SELECT j.evidence FROM judgment j JOIN event e ON e.event_id = j.event_id "
            "WHERE j.method = 'a7' AND e.run_id = 'r-fixture-b' AND e.source = 'load.jsonl:3'"
        ).fetchone()
    assert row is not None
    assert row[0]["rule"] == "a7-v2"
    assert row[0]["selection"] == "CONFLICT"
    assert row[0]["candidate"] is None
    assert row[0]["event_candidate"] == {
        "service": "usage-service",
        "operation": "POST /v1/quota-reservations",
        "error_type": "http_500",
    }
    provider = next(
        record
        for record in records
        if record["run_id"] == "r-fixture-b"
        and record["evidence_ref"]["trace_id"] == "0971d5eace0748ccf10549bde9f74173"
    )
    assert provider["root_cause_candidate"] == {
        "service": "llm-provider",
        "operation": "POST /v1/chat/completions",
        "error_type": "timeout",
    }
    deferred = [record for record in records if record["decision"] == "DEFERRED"]
    assert all(
        record["incident_id"] is None and record["root_cause_candidate"] is None for record in deferred
    )


def _judgment_id_of(schema: str, event_id: str) -> str:
    with connect(schema=schema) as connection:
        row = connection.execute(
            "SELECT judgment_id FROM judgment WHERE event_id = %s AND method = 'a2'", (event_id,)
        ).fetchone()
    assert row is not None
    return str(row[0])


def test_cli_alert_worker_processes_queue_and_reports_status(scoped_url, schema):
    run(["migrate"])
    assert run(["ingest", "--runs-dir", str(FIXTURE_RUNS), "--run-id", "r-fixture-b"])[0] == 0
    with connect(schema=schema) as connection:
        connection.execute(
            "INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, received_at) "
            "SELECT run_id || '/' || source, 'g1', event_id, 'fp', observed_at, now() FROM event"
        )
        count = connection.execute("SELECT count(*) FROM alert").fetchone()[0]
        connection.execute(
            "INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at) "
            "VALUES ('g1', 'PENDING', %s, now() - interval '1 second', now(), now())",  # 컨테이너 DB 시계가 호스트보다 앞서는 경우 대비
            (count,),
        )
    code, out = run(
        ["alerts", "work", "--owner", "w1", "--idle-exit-seconds", "0", "--poll-interval", "0.01"]
    )
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "ready w1"
    summary = json.loads(lines[-1])
    assert summary["outcomes"].get("DONE") == 1, summary
    code, status = run(["alerts", "status"])
    assert json.loads(status) == {"jobs": {"DONE": 1}, "backlog": 0, "dead_letters": 0}
    assert run(["alerts", "reprocess-dlq"]) == (0, "reprocessed 0 dead-letter group job(s)\n")
