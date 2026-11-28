"""CLI 전체 흐름: 실제 PostgreSQL 임시 스키마 대상 migrate → ingest → classify → export → review."""

import io
import json

import pytest
from factories import FIXTURE_RUNS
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


def run(argv: list[str], stdin: str = "") -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(argv, stdin=io.StringIO(stdin), stdout=out)
    return code, out.getvalue()


def test_cli_runs_full_flow_and_refuses_reset_after_review(scoped_url, schema, tmp_path, capsys):
    code, migrated = run(["migrate"])
    assert code == 0
    assert [line.split()[1] for line in migrated.splitlines()] == ["V1", "V2", "V3"]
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


def _judgment_id_of(schema: str, event_id: str) -> str:
    with connect(schema=schema) as connection:
        row = connection.execute(
            "SELECT judgment_id FROM judgment WHERE event_id = %s AND method = 'a2'", (event_id,)
        ).fetchone()
    assert row is not None
    return str(row[0])
