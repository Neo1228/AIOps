"""실험 스키마 복원 도구 (`experiments/tools/schema_restore.py`, ADR-0077): 내보내기 → 스키마 재적재 → KPI 재계산."""

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg import sql

from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.application.automation_kpi import compute

pytestmark = pytest.mark.integration

TOOL = Path(__file__).resolve().parents[3] / "experiments" / "tools" / "schema_restore.py"
FIRST, SECOND = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
REMEDIATION = "33333333-3333-4333-8333-333333333333"
GROUP = "group-a@2026-12-07T08:05:00+00:00"
GROUP_2 = "group-b@2026-12-07T08:15:00+00:00"


@pytest.fixture(scope="module")
def restore():
    spec = importlib.util.spec_from_file_location("schema_restore", TOOL)
    module = importlib.util.module_from_spec(spec)
    sys.modules["schema_restore"] = module
    spec.loader.exec_module(module)
    return module


def monitor_export() -> dict:
    def alert(key: str, group: str, onset: str, sent: str) -> dict:
        return {
            "alert_key": key,
            "group_key": group,
            "onset": onset,
            "sent_at": sent,
            "received_at": sent,
            "signal": "TIMEOUT",
            "service": "chat-api",
            "value": 1.0,
            "baseline": 0.0,
            "threshold": 1.0,
            "decision": "NEW",
            "root_cause": "x",
            "incident_id": None,
        }

    def triage(identifier: int, incident: str, group: str, action: str, reason: str, at: str) -> dict:
        return {
            "id": identifier,
            "stage": "TRIAGE",
            "subject": f"incident:{incident}",
            "action": action,
            "reason": reason,
            "actor": "triage",
            "incident_id": incident,
            "group_key": group,
            "signature": "svc op",
            "repeat_of": None,
            "detail": {"root_cause": "x"},
            "decided_at": at,
            "correlated_to": None,
        }

    return {
        "alerts": [
            alert("TIMEOUT:chat-api@a", GROUP, "2026-12-07T08:09:45+00:00", "2026-12-07T08:10:05+00:00"),
            alert("TIMEOUT:chat-api@b", GROUP, "2026-12-07T08:09:50+00:00", "2026-12-07T08:10:06+00:00"),
            alert("TIMEOUT:chat-api@c", GROUP_2, "2026-12-07T08:19:45+00:00", "2026-12-07T08:20:05+00:00"),
        ],
        "incidents": [
            {
                "incident_id": FIRST,
                "group_key": GROUP,
                "fingerprint": "fp-a",
                "detected_at": "2026-12-07T08:10:06+00:00",
                "repeat_of": None,
                "first_onset": "2026-12-07T08:09:45+00:00",
                "root_cause": "x",
                "evidence_kinds": ["TRACE"],
            },
            {
                "incident_id": SECOND,
                "group_key": GROUP_2,
                "fingerprint": "fp-a",
                "detected_at": "2026-12-07T08:20:06+00:00",
                "repeat_of": FIRST,
                "first_onset": "2026-12-07T08:19:45+00:00",
                "root_cause": "x",
                "evidence_kinds": ["TRACE"],
            },
        ],
        "decisions": [
            triage(3, FIRST, GROUP, "REMEDIATE", "NEW_SIGNATURE", "2026-12-07T08:10:16+00:00"),
            triage(5, SECOND, GROUP_2, "PAGE", "NEW_SIGNATURE", "2026-12-07T08:20:16+00:00"),
        ],
    }


def remediation_export() -> dict:
    return {
        "remediations": [
            {
                "remediation_id": REMEDIATION,
                "incident_id": FIRST,
                "signature": "svc op",
                "root_service": "svc",
                "runbook": "raise-provider-timeout-chain",
                "runbook_level": 3,
                "level": 3,
                "confidence": "STRONG",
                "novelty": "NEW",
                "state": "VERIFIED",
                "reason": "SIGNALS_NORMAL",
                "targets": [{"signal": "TIMEOUT", "service": "chat-api", "threshold": 1.0}],
                "saved": {"k": "v"},
                "proposed_at": "2026-12-07T08:10:16+00:00",
                "approval_deadline": None,
                "started_at": "2026-12-07T08:10:17+00:00",
                "verify_deadline": "2026-12-07T08:12:17+00:00",
                "finished_at": "2026-12-07T08:12:00+00:00",
                "runbook_fingerprint": "abc",
            }
        ],
        "transitions": [
            {
                "id": 1,
                "remediation_id": REMEDIATION,
                "from_state": None,
                "to_state": "PROPOSED",
                "actor": "remediation",
                "reason": "PROPOSED",
                "detail": {},
                "at": "2026-12-07T08:10:16+00:00",
            },
            {
                "id": 2,
                "remediation_id": REMEDIATION,
                "from_state": "PROPOSED",
                "to_state": "EXECUTING",
                "actor": "remediation",
                "reason": "AUTO_APPROVED",
                "detail": {},
                "at": "2026-12-07T08:10:17+00:00",
            },
        ],
    }


def test_restored_schema_reproduces_export_columns_and_kpi(restore, connection) -> None:
    monitor, remediation = monitor_export(), remediation_export()
    assert restore.check_consistency(monitor) == []

    restore.load(connection, "it_restore", monitor, remediation)

    assert all(restore.verify(connection, monitor, remediation).values())
    kpi = compute(PostgresMonitoringRepository(connection).automation_kpi(datetime(2016, 1, 1, tzinfo=UTC)))
    assert (kpi.incidents, kpi.auto_verified, kpi.paged, kpi.human_calls) == (2, 1, 0, 1)
    assert kpi.mean_mttd_seconds == pytest.approx(21.0)
    assert kpi.mean_mttr_seconds == pytest.approx(114.0)


def test_placeholder_rows_are_marked_and_sequences_continue(restore, connection) -> None:
    restore.load(connection, "it_restore", monitor_export(), remediation_export())

    workers = {row[0] for row in connection.execute("SELECT worker FROM alert_analysis").fetchall()}
    sources = {row[0] for row in connection.execute("SELECT source FROM event").fetchall()}
    next_decision = connection.execute("SELECT nextval(pg_get_serial_sequence('automation_decision', 'id'))")

    assert workers == {restore.MARKER}
    assert all(source.startswith(f"{restore.MARKER}:") for source in sources)
    assert next_decision.fetchone()[0] == 6


def test_verify_failure_removes_only_new_schema_and_retry_restores(
    restore, schema, monkeypatch, capsys
) -> None:
    new_schema = f"it_{uuid4().hex[:12]}"
    entry = {"monitor": monitor_export(), "remediation": remediation_export(), "result": "test"}
    monkeypatch.setattr(restore, "discover", lambda _: ({new_schema: entry, schema: entry}, []))
    args = restore.parse_args(["--schema", new_schema, "--schema", schema])
    original_verify = restore.verify
    monkeypatch.setattr(restore, "verify", lambda *_: {"export": False})

    with restore.connect() as admin:
        try:
            assert restore.run(args, None) == 1
            reports = {r["schema"]: r for r in json.loads(capsys.readouterr().out)["reports"]}
            assert reports[new_schema]["status"] == "verify_failed"
            assert reports[new_schema]["checks"] == {"export": False}
            assert reports[schema]["status"] == "skipped_exists"
            assert (
                admin.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (new_schema,)).fetchone()
                is None
            )
            assert admin.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone()

            monkeypatch.setattr(restore, "verify", original_verify)
            assert restore.run(args, None) == 0
            reports = {r["schema"]: r for r in json.loads(capsys.readouterr().out)["reports"]}
            assert reports[new_schema]["status"] == "restored"
            assert reports[schema]["status"] == "skipped_exists"
        finally:
            admin.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(new_schema)))


def test_consistency_check_reports_first_onset_mismatch_and_dangling_reference(restore) -> None:
    monitor = monitor_export()
    monitor["incidents"][0]["first_onset"] = "2026-12-07T08:00:00+00:00"
    monitor["incidents"][1]["repeat_of"] = "99999999-9999-4999-8999-999999999999"

    problems = restore.check_consistency(monitor)

    assert any("first_onset" in problem for problem in problems)
    assert any("repeat_of" in problem for problem in problems)


@pytest.mark.parametrize("selection", [[], ["--schema", "other"], ["--exclude", "duplicate"]])
def test_conflicting_exports_block_all_schema_creation(
    restore, tmp_path, monkeypatch, capsys, selection
) -> None:
    for index, (schema, monitor) in enumerate(
        [
            ("duplicate", monitor_export()),
            ("duplicate", {**monitor_export(), "decisions": []}),
            ("other", monitor_export()),
        ]
    ):
        run = tmp_path / str(index)
        run.mkdir()
        (run / "monitor.json").write_text(json.dumps(monitor))
        (run / "remediation.json").write_text(json.dumps(remediation_export()))
        (run / "result.json").write_text(
            json.dumps({"schema": schema, "exports": ["monitor.json", "remediation.json"]})
        )

    def forbidden_connect(*args, **kwargs):
        pytest.fail("conflicting exports must block database access")

    monkeypatch.setattr(restore, "connect", forbidden_connect)
    assert restore.main(["--runs-dir", str(tmp_path), *selection]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["conflicts"][0]["schema"] == "duplicate"
    assert all(report["status"] == "blocked_conflict" for report in summary["reports"])


@pytest.mark.parametrize("contents", ["empty", "decisions", "remediations", "alerts"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_empty_incident_exports_are_rejected_before_schema_creation(
    restore, monkeypatch, capsys, contents, dry_run
) -> None:
    monitor = {"incidents": [], "alerts": [], "decisions": []}
    remediation = {"remediations": [], "transitions": []}
    if contents == "decisions":
        monitor["decisions"] = monitor_export()["decisions"]
    elif contents == "remediations":
        remediation = remediation_export()
    elif contents == "alerts":
        monitor["alerts"] = monitor_export()["alerts"]
    entry = {"result": "result.json", "monitor": monitor, "remediation": remediation}
    monkeypatch.setattr(restore, "discover", lambda _: ({"example": entry}, []))

    def forbidden_connect(*args, **kwargs):
        pytest.fail("unsupported export must not access database")

    monkeypatch.setattr(restore, "connect", forbidden_connect)
    args = ["--dry-run"] if dry_run else []
    assert restore.main(args) == 1
    assert json.loads(capsys.readouterr().out)["reports"][0]["status"] == "unsupported_empty_incidents"
    assert restore.restore_schema(None, "example", entry)["status"] == "unsupported_empty_incidents"


@pytest.mark.parametrize("kind", ["file", "symlink", "dangling_symlink"])
def test_existing_output_blocks_restore_before_discovery(
    restore, tmp_path, monkeypatch, capsys, kind
) -> None:
    target = tmp_path / "evidence.json"
    output = tmp_path / "report.json"
    if kind != "dangling_symlink":
        target.write_text("original evidence")
    if kind == "file":
        output = target
    else:
        output.symlink_to(target)

    def forbidden_discover(*args):
        pytest.fail("existing output must block discovery and database access")

    monkeypatch.setattr(restore, "discover", forbidden_discover)
    assert restore.main(["--out", str(output)]) == 2
    assert "output already exists" in capsys.readouterr().err
    if kind != "dangling_symlink":
        assert target.read_text() == "original evidence"
    else:
        assert output.is_symlink()
        assert not target.exists()


def test_output_creation_race_preserves_existing_file(restore, tmp_path, monkeypatch) -> None:
    output = tmp_path / "report.json"
    original_open = Path.open

    def racing_open(path, *args, **kwargs):
        if path == output and args and args[0] == "x":
            with original_open(path, "w") as concurrent:
                concurrent.write("concurrent evidence")
        return original_open(path, *args, **kwargs)

    def forbidden_discover(*args):
        pytest.fail("output creation race must block discovery and database access")

    monkeypatch.setattr(Path, "open", racing_open)
    monkeypatch.setattr(restore, "discover", forbidden_discover)
    assert restore.main(["--out", str(output)]) == 2
    assert output.read_text() == "concurrent evidence"


def test_new_output_contains_summary(restore, tmp_path, monkeypatch, capsys) -> None:
    output = tmp_path / "new" / "report.json"
    monkeypatch.setattr(restore, "discover", lambda _: ({}, []))
    assert restore.main(["--dry-run", "--out", str(output)]) == 0
    assert json.loads(output.read_text()) == json.loads(capsys.readouterr().out)
