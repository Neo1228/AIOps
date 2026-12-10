"""실험 스키마 복원: 호스트에 남은 시험 내보내기(`export.json`·`remediation.json`)를 같은 이름의 스키마로 재적재 (ADR-0077).

입력 = `remediation_trial.py`가 시험 끝에 저장한 `monitor export`·`remediation export` JSON (시험 결과 JSON의 `schema`·`exports`).
적재 경로 = 프로젝트 마이그레이션(`schema_migrator.migrate`)으로 스키마 생성 후 원본 열을 그대로 INSERT.
소유자 = 접속 역할(`intelligence`). 이후 생성 스키마는 `ALTER DEFAULT PRIVILEGES`로 `intelligence_reader`가 자동 조회.

| 표 | 복원 | 근거 |
| --- | --- | --- |
| `alert_incident` | 내보내기 `incidents` 전 열 (분석 연결 `analysis_id`만 자리표시) | incident_id·group_key·fingerprint·detected_at·repeat_of |
| `alert` | 내보내기 `alerts` (alert_key·group_key·onset·sent_at·received_at) | `event`·`fingerprint`는 자리표시 |
| `automation_decision` (TRIAGE) | 내보내기 `decisions` 전 열 (id 포함) | 원본 그대로 |
| `remediation`·`remediation_transition` | 조치 내보내기 전 열 (id 포함) | 원본 그대로 |
| 자리표시 행 | `observation_run`·`event`·`alert_analysis` | 외래 키 충족용. `restore-export` 표지(run_id 접두어·source 접두어·worker) |
| 미복원 | `alert_judgment`·DETECT 결정·`event` 본문·근거·`alert_group_job`·`alert_analysis` 통계 | 내보내기에 없음. 값을 만들어 넣지 않음 |

복원 후 같은 스키마에서 `monitor export`·`remediation export`와 같은 질의를 다시 실행해 입력 JSON과 열 단위로 비교(검증 실패 시 이 실행이 만든 스키마 제거 후 비0 종료).
기존 스키마는 덮어쓰지 않음(존재하면 건너뜀). 시험 장애 주입은 하지 않음.

사용 (저장소 루트, intelligence-db localhost:5433):
  report_dir=$(mktemp -d)
  uv run --project intelligence python experiments/tools/schema_restore.py --runs-dir experiments/runs \
      --exclude p8_p19 --exclude p8_p19b --out "$report_dir/restore-report.json"
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.persistence.database import connect
from incident_intelligence.persistence.schema_migrator import migrate
from incident_intelligence.remediation.adapters.postgres_remediation_repository import (
    PostgresRemediationRepository,
)
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
MARKER = "restore-export"
PLACEHOLDER_MESSAGE = "restore-export placeholder: original event not exported"
DECISION_COLUMNS = (
    "id",
    "stage",
    "subject",
    "action",
    "reason",
    "actor",
    "incident_id",
    "group_key",
    "signature",
    "repeat_of",
    "detail",
    "decided_at",
    "correlated_to",
)
REMEDIATION_COLUMNS = (
    "remediation_id",
    "incident_id",
    "signature",
    "root_service",
    "runbook",
    "runbook_level",
    "level",
    "confidence",
    "novelty",
    "state",
    "reason",
    "targets",
    "saved",
    "proposed_at",
    "approval_deadline",
    "started_at",
    "verify_deadline",
    "finished_at",
    "runbook_fingerprint",
)
TRANSITION_COLUMNS = ("id", "remediation_id", "from_state", "to_state", "actor", "reason", "detail", "at")
JSON_COLUMNS = frozenset({"detail", "targets", "saved"})
TIME_COLUMNS = frozenset(
    {"decided_at", "proposed_at", "approval_deadline", "started_at", "verify_deadline", "finished_at", "at"}
)
COMPARED_TIME_KEYS = TIME_COLUMNS | {"onset", "sent_at", "detected_at", "first_onset", "received_at"}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "experiments" / "runs")
    parser.add_argument("--schema", action="append", default=[], help="복원할 스키마 (미지정 = 발견한 전부)")
    parser.add_argument("--exclude", action="append", default=[], help="복원 제외 스키마 (반복 지정)")
    parser.add_argument("--dry-run", action="store_true", help="발견·정합성 점검만, DB 변경 없음")
    parser.add_argument("--out", type=Path, help="복원 보고서 JSON")
    return parser.parse_args(argv)


def at(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def resolve(path: str, base: Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate
    return ROOT / candidate if (ROOT / candidate).exists() else base / candidate


def discover(runs_dir: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    """시험 결과 JSON(`schema`·`exports`) → 스키마별 내보내기 쌍. 같은 스키마의 재평가 결과는 내용 일치 시 1건."""
    found: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, str]] = []
    for result in sorted(runs_dir.glob("*/*.json")):
        try:
            body = json.loads(result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(body, dict) or "schema" not in body or len(body.get("exports", [])) != 2:
            continue
        monitor_path, remediation_path = (resolve(p, result.parent) for p in body["exports"])
        if not monitor_path.exists() or not remediation_path.exists():
            continue
        entry = {
            "schema": body["schema"],
            "result": str(result.relative_to(ROOT)) if result.is_relative_to(ROOT) else str(result),
            "monitor": json.loads(monitor_path.read_text(encoding="utf-8")),
            "remediation": json.loads(remediation_path.read_text(encoding="utf-8")),
        }
        known = found.get(body["schema"])
        if known is None:
            found[body["schema"]] = entry
        elif (known["monitor"], known["remediation"]) != (entry["monitor"], entry["remediation"]):
            conflicts.append({"schema": body["schema"], "results": f"{known['result']} != {entry['result']}"})
    return found, conflicts


def check_consistency(monitor: dict[str, list[dict[str, Any]]]) -> list[str]:
    """적재 전 내보내기 자체 점검: 그룹 최초 onset 일치, 키 중복·끊긴 참조 없음."""
    problems: list[str] = []
    first: dict[str, str] = {}
    for alert in monitor["alerts"]:
        group = alert["group_key"]
        first[group] = min(alert["onset"], first.get(group, alert["onset"]))
    ids = {incident["incident_id"] for incident in monitor["incidents"]}
    for incident in monitor["incidents"]:
        if first.get(incident["group_key"]) != incident["first_onset"]:
            problems.append(f"first_onset 불일치 {incident['incident_id']}")
        if incident["repeat_of"] and incident["repeat_of"] not in ids:
            problems.append(f"repeat_of 끊김 {incident['incident_id']}")
    for decision in monitor["decisions"]:
        for key in ("incident_id", "repeat_of", "correlated_to"):
            if decision[key] and decision[key] not in ids:
                problems.append(f"결정 {key} 끊김 {decision['id']}")
    if len({a["alert_key"] for a in monitor["alerts"]}) != len(monitor["alerts"]):
        problems.append("alert_key 중복")
    return problems


def values(row: dict[str, Any], columns: tuple[str, ...]) -> list[Any]:
    out: list[Any] = []
    for column in columns:
        value = row.get(column)  # 내보내기 이후 추가된 열(예: runbook_fingerprint V0013)은 원본에 없음 → NULL
        if column in JSON_COLUMNS:
            if value is None:
                value = {} if column != "targets" else []
            out.append(Jsonb(value))
        elif column in TIME_COLUMNS:
            out.append(at(value))
        else:
            out.append(value)
    return out


def insert(connection: psycopg.Connection, table: str, columns: tuple[str, ...], row: list[Any]) -> None:
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() * len(columns)),
    )
    connection.execute(query, row)


def load(
    connection: psycopg.Connection,
    schema: str,
    monitor: dict[str, list[dict[str, Any]]],
    remediation: dict[str, list[dict[str, Any]]],
) -> None:
    """한 트랜잭션. 부모 자리표시 행 → alert_incident → alert → TRIAGE 결정 → 조치·전이."""
    run_id = f"{MARKER}-{schema}"
    onsets = [at(alert["onset"]) for alert in monitor["alerts"]] + [
        at(incident["detected_at"]) for incident in monitor["incidents"]
    ]
    group_members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for alert in monitor["alerts"]:
        group_members[alert["group_key"]].append(alert)
    with connection.transaction():
        connection.execute(
            "INSERT INTO observation_run (run_id, started_at, ended_at) VALUES (%s, %s, %s)",
            (run_id, min(onsets), max(onsets)),
        )
        events: dict[str, UUID] = {}
        for alert in monitor["alerts"]:
            events[alert["alert_key"]] = uuid5(NAMESPACE_URL, f"{run_id}/event/{alert['alert_key']}")
            connection.execute(
                "INSERT INTO event (event_id, run_id, source, observed_at, service, error_code, message)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    events[alert["alert_key"]],
                    run_id,
                    f"{MARKER}:{alert['alert_key']}",
                    at(alert["onset"]),
                    alert["service"] or "unknown",
                    alert["signal"],
                    PLACEHOLDER_MESSAGE,
                ),
            )
        analyses: dict[str, UUID] = {}
        for incident in monitor["incidents"]:
            group = incident["group_key"]
            if group in analyses:
                continue
            analyses[group] = uuid5(NAMESPACE_URL, f"{run_id}/analysis/{group}")
            members = len(group_members[group])
            detected = at(incident["detected_at"])
            connection.execute(
                "INSERT INTO alert_analysis (analysis_id, group_key, mode, kind, worker, attempt, member_count,"
                " judged_count, processing_ms, started_at, finished_at)"
                " VALUES (%s, %s, 'QUEUE', 'FULL', %s, 1, %s, %s, 0, %s, %s)",
                (analyses[group], group, MARKER, members, members, detected, detected),
            )
        for incident in monitor["incidents"]:
            connection.execute(
                "INSERT INTO alert_incident (incident_id, group_key, fingerprint, analysis_id, detected_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (
                    incident["incident_id"],
                    incident["group_key"],
                    incident["fingerprint"],
                    analyses[incident["group_key"]],
                    at(incident["detected_at"]),
                ),
            )
        for incident in monitor["incidents"]:
            if incident["repeat_of"]:
                connection.execute(
                    "UPDATE alert_incident SET repeat_of = %s WHERE incident_id = %s",
                    (incident["repeat_of"], incident["incident_id"]),
                )
        for alert in monitor["alerts"]:
            connection.execute(
                "INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, first_sent_at,"
                " received_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    alert["alert_key"],
                    alert["group_key"],
                    events[alert["alert_key"]],
                    "",
                    at(alert["onset"]),
                    at(alert["sent_at"]),
                    at(alert["received_at"]),
                ),
            )
        for decision in monitor["decisions"]:
            insert(connection, "automation_decision", DECISION_COLUMNS, values(decision, DECISION_COLUMNS))
        for row in remediation["remediations"]:
            insert(connection, "remediation", REMEDIATION_COLUMNS, values(row, REMEDIATION_COLUMNS))
        for row in remediation["transitions"]:
            insert(connection, "remediation_transition", TRANSITION_COLUMNS, values(row, TRANSITION_COLUMNS))
        for table in ("automation_decision", "remediation_transition"):
            connection.execute(
                sql.SQL(
                    "SELECT setval(pg_get_serial_sequence({}, 'id'), COALESCE(max(id), 1), max(id) IS NOT NULL)"
                    " FROM {}"
                ).format(sql.Literal(table), sql.Identifier(table))
            )


def verify(
    connection: psycopg.Connection,
    monitor: dict[str, list[dict[str, Any]]],
    remediation: dict[str, list[dict[str, Any]]],
) -> dict[str, bool]:
    """복원 스키마에서 내보내기 질의를 다시 실행해 복원 대상 열을 원본과 비교 (시각은 순간 단위 비교)."""
    exported = PostgresMonitoringRepository(connection).export()
    restored_remediation = PostgresRemediationRepository(connection).export()

    def normal(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> list[tuple[Any, ...]]:
        return [
            tuple(
                at(row.get(k)) if isinstance(row.get(k), str) and k in COMPARED_TIME_KEYS else row.get(k)
                for k in keys
            )
            for row in rows
        ]

    incident_keys = ("incident_id", "group_key", "fingerprint", "detected_at", "repeat_of", "first_onset")
    # 복원 `alerts` 질의는 DETECT 결정 조인이라 비어 있음: 복원 대상 열은 `alert` 표를 직접 조회해 비교
    rows = connection.execute(
        "SELECT alert_key, group_key, occurred_at, first_sent_at, received_at FROM alert ORDER BY occurred_at, alert_key"
    ).fetchall()
    restored_alerts = [tuple(row) for row in rows]
    original_alerts = sorted(
        (
            (a["alert_key"], a["group_key"], at(a["onset"]), at(a["sent_at"]), at(a["received_at"]))
            for a in monitor["alerts"]
        ),
        key=lambda t: (t[2], t[0]),
    )
    return {
        "alerts": restored_alerts == original_alerts,
        "incidents": normal(exported["incidents"], incident_keys)
        == normal(monitor["incidents"], incident_keys),
        "decisions": normal(exported["decisions"], DECISION_COLUMNS)
        == normal(monitor["decisions"], DECISION_COLUMNS),
        "remediations": normal(restored_remediation["remediations"], REMEDIATION_COLUMNS)
        == normal(remediation["remediations"], REMEDIATION_COLUMNS),
        "transitions": normal(restored_remediation["transitions"], TRANSITION_COLUMNS)
        == normal(remediation["transitions"], TRANSITION_COLUMNS),
    }


def restore_schema(admin: psycopg.Connection, schema: str, entry: dict[str, Any]) -> dict[str, Any]:
    monitor, remediation = entry["monitor"], entry["remediation"]
    report: dict[str, Any] = {
        "schema": schema,
        "source": entry["result"],
        "incidents": len(monitor["incidents"]),
        "alerts": len(monitor["alerts"]),
        "decisions": len(monitor["decisions"]),
        "remediations": len(remediation["remediations"]),
        "transitions": len(remediation["transitions"]),
    }
    if not monitor["incidents"]:
        return {**report, "status": "unsupported_empty_incidents"}
    exists = admin.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone()
    if exists:
        return {**report, "status": "skipped_exists"}
    admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with connect(schema=schema) as scoped:
            migrate(scoped)
            if monitor["incidents"] or monitor["alerts"]:
                load(scoped, schema, monitor, remediation)
            checks = verify(scoped, monitor, remediation) if monitor["incidents"] else {}
    except Exception:
        # 이 실행이 만든 스키마만 제거 (실패한 부분 복원 잔여물 방지)
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        raise
    if not all(checks.values()):
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    absent = sorted(
        {
            c
            for c in REMEDIATION_COLUMNS
            if remediation["remediations"] and c not in remediation["remediations"][0]
        }
    )
    if absent:
        report["columns_absent_in_export"] = absent
    return {**report, "status": "restored" if all(checks.values()) else "verify_failed", "checks": checks}


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    with ExitStack() as stack:
        output = None
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            try:
                output = stack.enter_context(args.out.open("x", encoding="utf-8"))
            except FileExistsError:
                print(f"error: output already exists: {args.out}", file=sys.stderr)
                return 2
        return run(args, output)


def run(args: argparse.Namespace, output: Any) -> int:
    found, conflicts = discover(args.runs_dir)
    wanted = args.schema or sorted(found)
    wanted = [s for s in wanted if s not in args.exclude]
    reports: list[dict[str, Any]] = []
    for schema in wanted:
        if conflicts:
            reports.append({"schema": schema, "status": "blocked_conflict"})
        elif schema not in found:
            reports.append({"schema": schema, "status": "no_export"})
        elif not found[schema]["monitor"]["incidents"]:
            reports.append({"schema": schema, "status": "unsupported_empty_incidents"})
        elif problems := check_consistency(found[schema]["monitor"]):
            reports.append({"schema": schema, "status": "inconsistent_export", "problems": problems})
    skip = {r["schema"] for r in reports}
    if not args.dry_run and not conflicts and len(skip) < len(wanted):
        with connect() as admin:
            for schema in wanted:
                if schema not in skip:
                    reports.append(restore_schema(admin, schema, found[schema]))
    elif args.dry_run and not conflicts:
        reports += [
            {"schema": s, "status": "dry_run", "incidents": len(found[s]["monitor"]["incidents"])}
            for s in wanted
            if s not in skip
        ]
    summary = {
        "restored": sum(1 for r in reports if r["status"] == "restored"),
        "incidents_restored": sum(r.get("incidents", 0) for r in reports if r["status"] == "restored"),
        "excluded": sorted(args.exclude),
        "conflicts": conflicts,
        "reports": reports,
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n"
    if output is not None:
        output.write(text)
    print(text)
    failed = any(
        r["status"] in {"verify_failed", "inconsistent_export", "unsupported_empty_incidents"}
        for r in reports
    ) or bool(conflicts)
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except psycopg.Error as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(3)
