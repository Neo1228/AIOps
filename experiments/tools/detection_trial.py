"""감지·분류 자동화 측정 (P7-03): 상시 감시자(`monitor watch`)·Worker(`monitor work`) 실행 중 무장애 부하 → 장애 실행.

평가기 측 도구: 장애 시각은 정답 파일(evaluation/ground-truth/<run_id>.json)에서만 읽음 (분석 코드는 미참조, AGENTS.md R4).

| 지표 | 정의 |
| --- | --- |
| MTTD | 장애 주입(`injection_applied`) → 그 장애에 귀속된 첫 Incident 생성(`detected_at`) |
| 첫 알림 지연 | 장애 주입 → 귀속 알림 최초 전송(`first_sent_at`) |
| 귀속 | Incident 그룹의 최초 onset ∈ [주입, 해제 + `--attribution-grace-seconds`] |
| 오탐 | 어느 장애 구간에도 귀속되지 않는 Incident (무장애 부하·장애 실행 baseline·종료 대기 구간) |
| 미탐 | 귀속 Incident 0건인 장애 |
| 사람 호출 | 분류 결정 PAGE 수 (새 원인·판단 보류), 자동 종료 = AUTO_CLOSE 수 |
| 사람 명령 | 감시자·Worker 기동 후 종료까지 사람이 실행한 분석 명령 수 (자동 경로 = 0, 측정 도구의 내보내기 제외) |

시험마다 새 스키마(`p7_<이름>`) → 이전 Incident·원인 서명 없는 상태에서 시작 (첫 원인 = 새 원인).
종료 경로(`finally`)에서 스키마 전체를 `<이름>-logs/schema.dump`(`pg_dump -Fc`)로 저장 (ADR-0077, ADR-0080): 중단·실패 시험도 DB 상태 보존.

사용 (저장소 루트, 선행: make up 상태의 대상 시스템, intelligence-db localhost:5433):
  uv run --project intelligence python experiments/tools/detection_trial.py --name t1 \
      --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml --phase-seconds 20 --rps 1 \
      --traces-dir ../AIOps/infra/otel/output --out experiments/runs/p7/t1.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from incident_intelligence.persistence.database import connect, database_url
from incident_intelligence.persistence.schema_migrator import migrate
from psycopg import sql
from psycopg.conninfo import make_conninfo
from trial_dump import dump_schema_at_trial_end

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = re.compile(r"run_id=(r-\d{8}-[0-9a-f]{4})")
INTEL = [sys.executable, "-m", "incident_intelligence"]
EXPERIMENTS = ["uv", "run", "--project", "experiments", "--locked", "python", "-m"]
MANUAL_PROCEDURE = [
    "make intel ARGS='ingest --runs-dir experiments/runs --run-id <run_id>'",
    "make intel ARGS='collect-evidence --runs-dir experiments/runs --run-id <run_id>'",
    "make intel ARGS='classify --method a7'",
]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="시험 이름 (스키마 p7_<이름>)")
    parser.add_argument(
        "--scenario", type=Path, action="append", default=[], help="장애 시나리오 (반복 지정)"
    )
    parser.add_argument("--phase-seconds", type=float, default=20.0)
    parser.add_argument("--rps", type=float, default=1.0)
    parser.add_argument("--no-fault-seconds", type=float, default=120.0, help="장애 전 무장애 부하 길이")
    parser.add_argument("--cooldown-seconds", type=float, default=60.0, help="마지막 장애 후 감지·분석 대기")
    parser.add_argument("--attribution-grace-seconds", type=float, default=60.0)
    parser.add_argument("--prometheus-url", default="http://127.0.0.1:19090")
    parser.add_argument("--traces-dir", type=Path, default=ROOT / "infra" / "otel" / "output")
    parser.add_argument(
        "--watch-arg", action="append", default=[], help="monitor watch 추가 인자 (예: --min-windows=3)"
    )
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def at(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


class Service:
    """하위 프로세스 1개 (stdout → 로그 파일). ready 줄까지 대기."""

    def __init__(self, name: str, command: list[str], env: dict[str, str], log: Path) -> None:
        self.name = name
        self.log = log
        self._handle = log.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            command, env=env, stdout=self._handle, stderr=subprocess.STDOUT, text=True
        )
        deadline = time.monotonic() + 60
        while "ready" not in log.read_text(encoding="utf-8"):
            if self.process.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"{name} 기동 실패: {log.read_text(encoding='utf-8')[-2000:]}")
            time.sleep(0.2)

    def stop(self) -> dict[str, Any]:
        self.process.send_signal(signal.SIGTERM)
        try:
            self.process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self._handle.close()
        lines = self.log.read_text(encoding="utf-8").splitlines()
        summary = next((line for line in reversed(lines) if line.startswith("{")), None)
        return {"exit_code": self.process.returncode, "summary": json.loads(summary) if summary else None}


def run_fault(scenario: Path, args: argparse.Namespace, log: Path) -> dict[str, Any]:
    command = [
        *EXPERIMENTS,
        "aiops_experiments.runner",
        "--scenario",
        str(scenario),
        "--phase-seconds",
        str(args.phase_seconds),
        "--rps",
        str(args.rps),
        "--traces-dir",
        str(args.traces_dir),
    ]
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    log.write_text(completed.stdout + completed.stderr, encoding="utf-8")
    match = RUN_ID.search(completed.stdout)
    if match is None:
        raise RuntimeError(f"장애 실행 run_id 없음 (exit {completed.returncode}): {log}")
    run_id = match.group(1)
    truth = json.loads((ROOT / "evaluation" / "ground-truth" / f"{run_id}.json").read_text(encoding="utf-8"))
    events = truth.get("events") or []

    def first(name: str) -> str | None:
        return next((event["at"] for event in events if event["event"] == name), None)

    return {
        "run_id": run_id,
        "scenario_id": truth.get("scenario_id"),
        "status": truth.get("status"),
        "exit_code": completed.returncode,
        "expected_service": (truth.get("expected_root_cause") or {}).get("service"),
        "started_at": truth.get("started_at"),
        "ended_at": truth.get("ended_at"),
        "injection_applied": first("injection_applied"),
        "injection_removed": first("injection_removed"),
    }


def evaluate(
    export: dict[str, list[dict[str, Any]]], faults: list[dict[str, Any]], grace: timedelta
) -> dict[str, Any]:
    windows = []
    for fault in faults:
        applied, removed = at(fault["injection_applied"]), at(fault["injection_removed"])
        if applied is None:
            continue
        windows.append((fault, applied, (removed or at(fault["ended_at"]) or applied) + grace))

    def attributed(onset: datetime | None) -> dict[str, Any] | None:
        if onset is None:
            return None
        return next((fault for fault, low, high in windows if low <= onset <= high), None)

    incidents = []
    for incident in export["incidents"]:
        fault = attributed(at(incident["first_onset"]))
        incidents.append({**incident, "fault_run_id": fault["run_id"] if fault else None})
    by_incident = {incident["incident_id"]: incident for incident in incidents}
    alerts_by_group: dict[str, list[dict[str, Any]]] = {}
    for alert in export["alerts"]:
        alerts_by_group.setdefault(alert["group_key"], []).append(alert)

    per_fault = []
    for fault, applied, high in windows:
        mine = [incident for incident in incidents if incident["fault_run_id"] == fault["run_id"]]
        mine_alerts = [
            alert for alert in export["alerts"] if (onset := at(alert["onset"])) and applied <= onset <= high
        ]
        first_incident = min((at(incident["detected_at"]) for incident in mine), default=None)
        first_alert = min((at(alert["sent_at"]) for alert in mine_alerts), default=None)
        services = {(incident["root_cause"] or "").split(" ")[0] for incident in mine}
        per_fault.append(
            {
                **fault,
                "detected": bool(mine),
                "incidents": len(mine),
                "alerts": len(mine_alerts),
                "signals": sorted({f"{alert['signal']}:{alert['service']}" for alert in mine_alerts}),
                "root_causes": sorted(
                    {incident["root_cause"] for incident in mine if incident["root_cause"]}
                ),
                "expected_service_in_root_causes": fault["expected_service"] in services,
                "mttd_seconds": (first_incident - applied).total_seconds() if first_incident else None,
                "first_alert_seconds": (first_alert - applied).total_seconds() if first_alert else None,
            }
        )
    decisions = export["decisions"]

    def page_fault(decision: dict[str, Any]) -> str | None:
        if decision["incident_id"]:
            return by_incident.get(decision["incident_id"], {}).get("fault_run_id")
        onsets = [at(alert["onset"]) for alert in alerts_by_group.get(decision["group_key"] or "", [])]
        fault = attributed(min((o for o in onsets if o), default=None))
        return fault["run_id"] if fault else None

    pages = [decision for decision in decisions if decision["action"] == "PAGE"]
    false_positives = [incident for incident in incidents if incident["fault_run_id"] is None]
    return {
        "faults": per_fault,
        "misses": sum(1 for fault in per_fault if not fault["detected"]),
        "false_positive_incidents": len(false_positives),
        "false_positive_detail": [
            {key: incident[key] for key in ("incident_id", "group_key", "first_onset", "root_cause")}
            for incident in false_positives
        ],
        "alerts": len(export["alerts"]),
        "alerts_by_signal": dict(sorted(Counter(alert["signal"] for alert in export["alerts"]).items())),
        "incidents": len(incidents),
        "human_pages": len(pages),
        "human_pages_for_faults": sum(1 for decision in pages if page_fault(decision)),
        "auto_closed": sum(1 for decision in decisions if decision["action"] == "AUTO_CLOSE"),
        "page_reasons": sorted(decision["reason"] for decision in pages),
        "human_commands_automated": 0,
        "manual_procedure_commands_per_run": len(MANUAL_PROCEDURE),
        "manual_procedure": MANUAL_PROCEDURE,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    schema = "p7_" + re.sub(r"[^a-z0-9_]", "_", args.name.lower())
    out_dir = args.out.parent / f"{args.out.stem}-logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    with connect() as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    with connect(schema=schema) as scoped:
        migrate(scoped)
    conninfo = make_conninfo(database_url(), options=f"-c search_path={schema}")
    env = {**os.environ, "INTELLIGENCE_DATABASE_URL": conninfo}
    started = datetime.now(UTC)
    trace_file = args.traces_dir / "traces.jsonl"
    watch = Service(
        "watch",
        [*INTEL, "monitor", "watch", "--prometheus-url", args.prometheus_url, *args.watch_arg],
        env,
        out_dir / "watch.log",
    )
    work = Service(
        "work",
        [
            *INTEL,
            "monitor",
            "work",
            "--trace-file",
            str(trace_file),
            "--page-log",
            str(out_dir / "pages.jsonl"),
        ],
        env,
        out_dir / "work.log",
    )
    faults: list[dict[str, Any]] = []
    no_fault: dict[str, Any] = {}
    try:
        no_fault["started_at"] = datetime.now(UTC).isoformat()
        load = [*EXPERIMENTS, "aiops_experiments.loadgen", "--rps", str(args.rps)]
        load += ["--duration", str(args.no_fault_seconds), "--seed", "7"]
        completed = subprocess.run(load, cwd=ROOT, capture_output=True, text=True, check=False)
        (out_dir / "no-fault-load.log").write_text(completed.stdout + completed.stderr, encoding="utf-8")
        no_fault.update(ended_at=datetime.now(UTC).isoformat(), exit_code=completed.returncode)
        for index, scenario in enumerate(args.scenario):
            faults.append(run_fault(scenario, args, out_dir / f"fault-{index + 1}.log"))
        time.sleep(args.cooldown_seconds)
    finally:
        trial_error = sys.exception()
        try:
            processes = {"watch": watch.stop(), "work": work.stop()}
        finally:
            dump_schema_at_trial_end(schema, out_dir / "schema.dump", trial_error)
    ended = datetime.now(UTC)
    export_path = out_dir / "export.json"
    subprocess.run([*INTEL, "monitor", "export", "--out", str(export_path)], env=env, check=True)
    export = json.loads(export_path.read_text(encoding="utf-8"))
    result = {
        "name": args.name,
        "schema": schema,
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
        "settings": {
            "phase_seconds": args.phase_seconds,
            "rps": args.rps,
            "no_fault_seconds": args.no_fault_seconds,
            "cooldown_seconds": args.cooldown_seconds,
            "attribution_grace_seconds": args.attribution_grace_seconds,
            "watch_args": args.watch_arg,
            "trace_file": str(trace_file),
        },
        "no_fault_load": no_fault,
        "processes": processes,
        "metrics": evaluate(export, faults, timedelta(seconds=args.attribution_grace_seconds)),
        "export": str(export_path),
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except psycopg.Error as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(3)
