"""읽기 전용 Incident 조회 SQL: 임시 스키마에 행을 넣고 분류·타임라인·KPI 일치·쓰기 거절 확인 (ADR-0069), 전용 SELECT 역할의 권한 경계 (ADR-0073)."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from incident_intelligence.incident_query.adapters.postgres_incident_reader import (
    PostgresIncidentReader,
    PostgresScopeCatalog,
    connect_read_only,
)
from incident_intelligence.incident_query.application.queries import IncidentQueries
from incident_intelligence.incident_query.domain.incident import IncidentOutcome
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.automation_kpi import compute
from incident_intelligence.persistence.database import database_url

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)
TRACE = "0123456789abcdef0123456789abcdef"


def seed_incident(
    connection, name: str, offset: int, *, remediation: tuple | None, triage: str, human: bool, repeat_of=None
):
    """alert 1건 + a7 Incident 1건 + TRIAGE 결정 (+ 조치·전이). 반환: incident_id."""
    run_id = f"run-{name}"
    event_id, analysis_id, incident_id = uuid4(), uuid4(), uuid4()
    occurred = T0 + timedelta(minutes=offset)
    detected = occurred + timedelta(seconds=20)
    group_key = f"group-{name}"
    alert_key = f"TIMEOUT:chat-api@{name}"
    connection.execute(
        "INSERT INTO observation_run (run_id, started_at) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (run_id, T0),
    )
    connection.execute(
        "INSERT INTO event (event_id, run_id, source, observed_at, service, message, trace_id)"
        " VALUES (%s, %s, 'src', %s, 'chat-api', 'timeout', %s)",
        (event_id, run_id, occurred, TRACE if name == "auto" else None),
    )
    connection.execute(
        "INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, received_at)"
        " VALUES (%s, %s, %s, 'fp', %s, %s)",
        (alert_key, group_key, event_id, occurred, occurred),
    )
    connection.execute(
        "INSERT INTO alert_analysis (analysis_id, group_key, mode, kind, attempt, member_count, judged_count,"
        " processing_ms, started_at, finished_at) VALUES (%s, %s, 'QUEUE', 'FULL', 1, 1, 1, 1, %s, %s)",
        (analysis_id, group_key, detected, detected),
    )
    connection.execute(
        "INSERT INTO alert_incident (incident_id, group_key, fingerprint, analysis_id, detected_at)"
        " VALUES (%s, %s, 'fp', %s, %s)",
        (incident_id, group_key, analysis_id, detected),
    )
    connection.execute(
        "INSERT INTO alert_judgment (alert_key, analysis_id, fingerprint, decision, incident_id, root_cause,"
        " judged_at) VALUES (%s, %s, 'fp', 'NEW', %s, %s, %s)",
        (alert_key, analysis_id, incident_id, f"{name} root cause", detected),
    )
    connection.execute(
        "INSERT INTO automation_decision (stage, subject, action, reason, actor, detail, decided_at)"
        " VALUES ('DETECT', %s, 'ALERT', 'TIMEOUT', 'watch', %s::jsonb, %s)",
        (
            alert_key,
            '{"signal": "TIMEOUT", "service": "chat-api", "value": 3.0, "threshold": 1.0, "series": "up"}',
            occurred,
        ),
    )
    connection.execute(
        "INSERT INTO automation_decision (stage, subject, action, reason, actor, incident_id, repeat_of, detail,"
        " decided_at) VALUES ('TRIAGE', %s, %s, 'NEW_SIGNATURE', 'triage', %s, %s, %s::jsonb, %s)",
        (
            f"incident:{incident_id}",
            triage,
            incident_id,
            repeat_of,
            '{"root_cause": "triage cause"}',
            detected,
        ),
    )
    if remediation is not None:
        state, level, runbook = remediation
        remediation_id = uuid4()
        finished = detected + timedelta(minutes=2) if state in {"VERIFIED", "PAGED"} else None
        connection.execute(
            "INSERT INTO remediation (remediation_id, incident_id, root_service, runbook, runbook_level, level,"
            " confidence, novelty, state, proposed_at, finished_at, approval_deadline)"
            " VALUES (%s, %s, 'llm-provider', %s, %s, %s, 'STRONG', 'NEW', %s, %s, %s, %s)",
            (
                remediation_id,
                incident_id,
                runbook,
                None if runbook is None else level,
                level,
                state,
                detected,
                finished,
                detected + timedelta(minutes=5) if state == "AWAITING_APPROVAL" else None,
            ),
        )
        connection.execute(
            "INSERT INTO remediation_transition (remediation_id, to_state, actor, reason, detail, at)"
            " VALUES (%s, 'PROPOSED', 'remediation', 'PROPOSED', '{\"alerts\": [\"x\"], \"action\": \"ssm-put\"}', %s)",
            (remediation_id, detected),
        )
        connection.execute(
            "INSERT INTO remediation_transition (remediation_id, from_state, to_state, actor, reason, at)"
            " VALUES (%s, 'PROPOSED', %s, %s, 'DECIDED', %s)",
            (remediation_id, state, "operator" if human else "remediation", detected + timedelta(seconds=30)),
        )
    return incident_id


@pytest.fixture
def seeded(connection):
    ids = {
        "auto": seed_incident(
            connection,
            "auto",
            0,
            remediation=("VERIFIED", 3, "raise-timeout"),
            triage="REMEDIATE",
            human=False,
        ),
        "paged": seed_incident(
            connection, "paged", 10, remediation=("PAGED", 1, None), triage="PAGE", human=True
        ),
    }
    ids["closed"] = seed_incident(
        connection,
        "closed",
        20,
        remediation=None,
        triage="AUTO_CLOSE",
        human=False,
        repeat_of=ids["auto"],
    )
    return connection, ids


def test_records_classify_outcome_and_human_interventions(seeded) -> None:
    connection, ids = seeded

    records = {
        r.incident_id: r for r in PostgresIncidentReader(connection).records_since(T0 - timedelta(days=1))
    }

    assert records[ids["auto"]].outcome == IncidentOutcome.AUTO_REMEDIATED
    assert records[ids["paged"]].outcome == IncidentOutcome.HUMAN_REQUIRED
    assert records[ids["paged"]].human_interventions == 1
    assert records[ids["closed"]].outcome == IncidentOutcome.AUTO_CLOSED
    assert records[ids["auto"]].root_cause == "triage cause"
    assert records[ids["auto"]].alert_count == 1
    assert records[ids["auto"]].window is not None


def test_trace_ids_prefer_event_trace_and_skip_groups_without_trace(seeded) -> None:
    connection, _ = seeded

    traces = PostgresIncidentReader(connection).trace_ids(["group-auto", "group-paged", "group-missing"])

    assert traces == {"group-auto": TRACE}


def test_timeline_merges_alert_triage_and_transitions_in_time_order(seeded) -> None:
    connection, ids = seeded
    reader = PostgresIncidentReader(connection)
    record = reader.find_record(ids["paged"])
    assert record is not None

    entries, truncated = reader.timeline(record, 30)

    assert truncated is False
    assert [entry.kind for entry in entries] == ["ALERT", "TRIAGE", "REMEDIATION", "REMEDIATION"]
    assert entries[0].service == "chat-api"
    assert "series" not in entries[0].detail
    assert entries[0].detail["value"] == 3.0
    assert [entry.human for entry in entries if entry.kind == "REMEDIATION"] == [False, True]
    assert "alerts" not in entries[2].detail and entries[2].detail["action"] == "ssm-put"
    assert [entry.at for entry in entries] == sorted(entry.at for entry in entries)
    _, cut = reader.timeline(record, 0)
    assert cut is True


def test_kpi_through_queries_equals_cli_aggregation(seeded, schema) -> None:
    connection, _ = seeded

    @contextmanager
    def open_reader(name: str):
        with connect_read_only(name) as reader_connection:
            yield PostgresIncidentReader(reader_connection)

    queries = IncidentQueries(PostgresScopeCatalog(), open_reader, clock=lambda: T0 + timedelta(days=1))

    report = queries.automation_kpi([schema], False, None, 30)

    expected = compute(PostgresMonitoringRepository(connection).automation_kpi(T0 - timedelta(days=29)))
    assert report.kpi == expected
    assert (report.kpi.incidents, report.kpi.auto_verified, report.kpi.human_calls) == (3, 1, 1)
    assert report.kpi.human_interventions == 1


def test_scope_catalog_lists_schema_with_incident_count(seeded, schema) -> None:
    scopes = {scope.schema: scope for scope in PostgresScopeCatalog().scopes()}

    assert scopes[schema].incidents == 3
    assert not scopes[schema].operational


def test_read_only_connection_rejects_writes(seeded, schema) -> None:
    with connect_read_only(schema) as read_only:
        assert read_only.execute("SELECT count(*) FROM alert_incident").fetchone() == (3,)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            read_only.execute("DELETE FROM alert_incident")
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            read_only.execute("CREATE TABLE should_not_exist (id int)")


def test_connect_read_only_rejects_malformed_schema_name() -> None:
    with pytest.raises(ValueError, match="형식"):
        connect_read_only("public; DROP TABLE x")


READER_ROLE = "intelligence_reader"


def reader_url() -> str:
    """SELECT 전용 역할로 접속하는 URL. 선행: infra/intelligence-db/provision-reader.sh (신규 볼륨은 자동)."""
    return make_conninfo(database_url(), user=READER_ROLE, password=READER_ROLE)


def read_write_session(schema: str) -> psycopg.Connection:
    """세션 읽기 전용 옵션을 해제한 reader 연결: 남는 보호는 권한(GRANT)뿐."""
    options = f"-c search_path={schema} -c default_transaction_read_only=off"
    return psycopg.connect(reader_url(), autocommit=True, connect_timeout=5, options=options)


def test_reader_role_has_no_privileged_attributes(connection) -> None:
    row = connection.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles"
        " WHERE rolname = %s",
        (READER_ROLE,),
    ).fetchone()
    assert row == (False, False, False, False, False)


def test_reader_privilege_boundary_holds_when_session_read_only_is_disabled(seeded, schema) -> None:
    with read_write_session(schema) as reader:
        assert reader.execute("SHOW default_transaction_read_only").fetchone() == ("off",)
        assert reader.execute("SELECT count(*) FROM alert_incident").fetchone() == (3,)
        for statement in (
            "INSERT INTO observation_run (run_id, started_at) VALUES ('x', now())",
            "UPDATE alert_incident SET fingerprint = 'x'",
            "DELETE FROM alert_incident",
            "TRUNCATE alert_incident",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                reader.execute(statement)
        for statement in ("DROP TABLE alert_incident", "ALTER TABLE alert_incident ADD COLUMN x int"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="must be owner"):
                reader.execute(statement)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute(f"CREATE TABLE {schema}.should_not_exist (id int)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute("CREATE SCHEMA reader_should_not_create")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute("CREATE TEMP TABLE should_not_exist (id int)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute("SET ROLE intelligence")
        assert reader.execute("SELECT count(*) FROM alert_incident").fetchone() == (3,)


def test_schema_created_after_role_is_readable_without_extra_grant(schema) -> None:
    """DEFAULT PRIVILEGES: 역할 생성 뒤 소유자가 만든 스키마·테이블(실험 임시 스키마)도 별도 GRANT 없이 SELECT 가능."""
    with connect_read_only(schema, reader_url()) as reader:
        assert reader.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = %s", (schema,)
        ).fetchone() == (0,)
    with psycopg.connect(database_url(), autocommit=True) as owner:
        owner.execute(f"CREATE TABLE {schema}.later_table (id int)")
        owner.execute(f"INSERT INTO {schema}.later_table VALUES (1)")
    with connect_read_only(schema, reader_url()) as reader:
        assert reader.execute("SELECT count(*) FROM later_table").fetchone() == (1,)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            reader.execute("INSERT INTO later_table VALUES (2)")
