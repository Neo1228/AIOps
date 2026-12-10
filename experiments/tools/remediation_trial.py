"""조치 자동화 측정 (P8-03): 감시자·Worker(장애 상관 + runbook 조치) 실행 중 무장애 부하 → 장애 실행 N회.

평가기 측 도구: 장애 시각·실제 원인 서비스는 정답 파일(evaluation/ground-truth/<run_id>.json)에서만 읽음 (분석 코드는 미참조, R4).

| 지표 | 정의 |
| --- | --- |
| 장애당 Incident | 장애 구간에 귀속된 장애 대표(분류 결정 PAGE·AUTO_CLOSE·REMEDIATE) + 판단 보류 호출 수 |
| 사람 개입 | 사람 호출(분류 PAGE, 조치 PAGED 진입: 거절 제외) + 승인 판단(APPROVED·REJECTED) |
| 자동 처리 | 사람 개입 0건으로 조치 VERIFIED |
| MTTR | 장애 주입(`injection_applied`) → 조치 확인 완료(신호 정상화, remediation `finished_at` VERIFIED) |
| 잘못된 자동 조치 | 실행된 조치(ACTION_EXECUTED) 중 runbook 대상 서비스 ≠ 정답 원인 서비스, 또는 장애 구간 밖 조치 |
| 실험기 해제 선행 | 조치 실행 시각 > 실험기 해제(`injection_removed`) = 조치 효과 측정 불가 (MTTR 제외) |

승인 = 운영자 모사: AWAITING_APPROVAL 발견 즉시(+`--approval-delay-seconds`) 승인 CLI 실행 (사람 개입 1건으로 집계, 사람 반응 시간 미반영).
단계 길이: 원본 시나리오의 [phases]만 교체한 사본(로그 디렉터리) 사용. hold를 길게 → 조치가 실험기 해제보다 먼저 장애 해소.
설정 원복 (실험기 측): 장애 사이·종료 시 조치가 바꾼 SSM 파라미터(`--reset-parameter`)를 시험 시작 값으로 복원·반영 대기
(운영의 사후 정상화 모사, 다음 장애가 같은 조건에서 시작). 원복 기록 = 결과 `parameter_resets`.

사용 (저장소 루트, 선행: make up + make llm-up, intelligence-db localhost:5433):
  uv run --project intelligence python experiments/tools/remediation_trial.py --name t1 \
      --scenario evaluation/scenarios/S03-db-connection-pool-exhaustion.toml \
      --scenario evaluation/scenarios/S06-provider-latency.toml --out experiments/runs/p8/t1.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from detection_trial import EXPERIMENTS, INTEL, ROOT, RUN_ID, Service, at

sys.path.insert(0, str(ROOT / "experiments" / "src"))
from incident_intelligence.persistence.database import connect, database_url
from incident_intelligence.persistence.schema_migrator import migrate
from psycopg import sql
from psycopg.conninfo import make_conninfo

from aiops_experiments.runner.parameters import reset_parameter_names  # noqa: E402

PHASES = re.compile(r"\[phases\]\n(?:[a-z_]+\s*=\s*[0-9.]+\n)+")
PRIMARY_ACTIONS = {"PAGE", "AUTO_CLOSE", "REMEDIATE"}
HUMAN_DECISIONS = {"APPROVED", "REJECTED"}
TERMINAL = {"VERIFIED", "PAGED"}
OPERATOR = "trial-operator"
# 수동 기준선 (정의): 사람 호출 1 + 사람이 조치 명령 실행 1 (P7 상관 전 측정 호출 수는 EXP-0013)
MANUAL_INTERVENTIONS_PER_FAULT = 2
POOL_PARAMETER = "/aiops/target/usage-service/db-max-pool-size"


class TrialService(Service):
    """기동 중 실패해도 이미 생성된 프로세스와 로그 핸들 정리."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        try:
            super().__init__(*args, **kwargs)
        except BaseException:
            try:
                if hasattr(self, "process"):
                    self.stop()
            except Exception as error:
                print(f"경고: 서비스 기동 정리 실패: {error}", file=sys.stderr)
            finally:
                if hasattr(self, "_handle") and not self._handle.closed:
                    try:
                        self._handle.close()
                    except Exception as error:
                        print(f"경고: 서비스 로그 정리 실패: {error}", file=sys.stderr)
            raise


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="시험 이름 (스키마 p8_<이름>)")
    parser.add_argument(
        "--scenario", type=Path, action="append", default=[], help="장애 시나리오 (반복 지정)"
    )
    parser.add_argument("--rps", type=float, default=1.0)
    parser.add_argument("--baseline-seconds", type=float, default=20.0)
    parser.add_argument("--inject-seconds", type=float, default=10.0)
    parser.add_argument("--hold-seconds", type=float, default=150.0)
    parser.add_argument("--remove-seconds", type=float, default=10.0)
    parser.add_argument("--recover-seconds", type=float, default=20.0)
    parser.add_argument("--no-fault-seconds", type=float, default=75.0, help="첫 장애 전 무장애 부하 길이")
    parser.add_argument(
        "--settle-max-seconds", type=float, default=150.0, help="장애 사이 조치 종료 대기 상한"
    )
    parser.add_argument("--quiet-seconds", type=float, default=45.0, help="장애 사이 새 알림 없음 조건")
    parser.add_argument(
        "--gap-seconds", type=float, default=20.0, help="장애 사이 무장애 부하 (상관 window 분리)"
    )
    parser.add_argument("--cooldown-seconds", type=float, default=20.0)
    parser.add_argument("--attribution-grace-seconds", type=float, default=60.0)
    parser.add_argument("--approval-delay-seconds", type=float, default=0.0)
    parser.add_argument("--approval-timeout-seconds", type=float, default=120.0)
    parser.add_argument("--evidence-window-seconds", type=float, default=90.0)
    parser.add_argument("--prometheus-url", default="http://127.0.0.1:19090")
    parser.add_argument("--traces-dir", type=Path, default=ROOT / "infra" / "otel" / "output")
    parser.add_argument("--runbooks", type=Path, default=ROOT / "intelligence" / "runbooks" / "testbed.toml")
    parser.add_argument("--ssm-endpoint-url", default="http://127.0.0.1:4566")
    parser.add_argument(
        "--reset-parameter", action="append", default=None, help="장애 사이 원복 SSM 파라미터"
    )
    parser.add_argument(
        "--reset-wait-seconds", type=float, default=10.0, help="원복 반영 대기 (usage-service 5초 주기)"
    )
    parser.add_argument(
        "--evaluate-only", action="store_true", help="실행 없이 기존 로그·내보내기로 결과 재계산"
    )
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args(argv)


def trial_scenario(source: Path, args: argparse.Namespace, target: Path) -> Path:
    phases = (
        "[phases]\n"
        f"baseline = {args.baseline_seconds:g}\ninject = {args.inject_seconds:g}\nhold = {args.hold_seconds:g}\n"
        f"remove = {args.remove_seconds:g}\nrecover = {args.recover_seconds:g}\n"
    )
    text, count = PHASES.subn(phases, source.read_text(encoding="utf-8"))
    if count != 1:
        raise ValueError(f"[phases] 절 1개 필요: {source}")
    target.write_text(f"# 조치 측정용 단계 길이 사본 (원본 {source})\n" + text, encoding="utf-8")
    return target


def run_fault(scenario: Path, args: argparse.Namespace, log: Path) -> dict[str, Any]:
    command = [*EXPERIMENTS, "aiops_experiments.runner", "--scenario", str(scenario), "--rps", str(args.rps)]
    command += ["--no-traces", "--no-container-logs"]
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    log.write_text(
        completed.stdout + completed.stderr + f"\nexit_code={completed.returncode}\n", encoding="utf-8"
    )
    return fault_of_log(log)


def fault_of_log(log: Path) -> dict[str, Any]:
    text = log.read_text(encoding="utf-8")
    match = RUN_ID.search(text)
    exit_code = re.search(r"exit_code=(-?\d+)", text)
    if match is None:
        raise RuntimeError(f"장애 실행 run_id 없음: {log}")
    run_id = match.group(1)
    truth = json.loads((ROOT / "evaluation" / "ground-truth" / f"{run_id}.json").read_text(encoding="utf-8"))
    events = truth.get("events") or []

    def first(name: str) -> str | None:
        return next((event["at"] for event in events if event["event"] == name), None)

    return {
        "run_id": run_id,
        "scenario_id": truth.get("scenario_id"),
        "status": truth.get("status"),
        "exit_code": int(exit_code.group(1)) if exit_code else None,
        "expected_service": (truth.get("expected_root_cause") or {}).get("service"),
        "started_at": truth.get("started_at"),
        "ended_at": truth.get("ended_at"),
        "inject_started": next(
            (e["at"] for e in events if e["event"] == "phase_started" and e.get("phase") == "inject"), None
        ),
        "injection_applied": first("injection_applied"),
        "injection_removed": first("injection_removed"),
    }


class Approver(threading.Thread):
    """운영자 모사: 승인 대기 조치를 승인 CLI로 승인 (사람 개입 1건)."""

    def __init__(self, conninfo: str, env: dict[str, str], delay: float, log: Path) -> None:
        super().__init__(daemon=True)
        self._conninfo = conninfo
        self._env = env
        self._delay = delay
        self._log = log
        self._stop = threading.Event()
        self.approved: list[dict[str, Any]] = []

    def run(self) -> None:
        seen: set[str] = set()
        with psycopg.connect(self._conninfo, autocommit=True) as connection:
            while not self._stop.is_set():
                rows = connection.execute(
                    "SELECT remediation_id::text FROM remediation WHERE state = 'AWAITING_APPROVAL'"
                ).fetchall()
                for (remediation_id,) in rows:
                    if remediation_id in seen:
                        continue
                    seen.add(remediation_id)
                    self._stop.wait(self._delay)
                    command = [*INTEL, "remediation", "approve", remediation_id, "--actor", OPERATOR]
                    done = subprocess.run(command, env=self._env, capture_output=True, text=True, check=False)
                    self.approved.append(
                        {
                            "remediation_id": remediation_id,
                            "at": datetime.now(UTC).isoformat(),
                            "exit": done.returncode,
                        }
                    )
                    with self._log.open("a", encoding="utf-8") as handle:
                        handle.write(done.stdout + done.stderr)
                self._stop.wait(1.0)

    def stop(self) -> None:
        self._stop.set()
        self.join(timeout=10)


def ssm(endpoint: str, action: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/",
        data=json.dumps(body).encode("utf-8"),
        headers={"X-Amz-Target": f"AmazonSSM.{action}", "Content-Type": "application/x-amz-json-1.1"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 (로컬 Floci)
        return json.loads(response.read().decode("utf-8") or "{}")


def parameter(endpoint: str, name: str) -> str:
    return str(ssm(endpoint, "GetParameter", {"Name": name})["Parameter"]["Value"])


def reset_parameters(
    args: argparse.Namespace, original: dict[str, str], resets: list[dict[str, Any]]
) -> None:
    changed = False
    failures = []
    for name, value in original.items():
        try:
            current = parameter(args.ssm_endpoint_url, name)
            if current != value:
                ssm(
                    args.ssm_endpoint_url,
                    "PutParameter",
                    {"Name": name, "Value": value, "Type": "String", "Overwrite": True},
                )
                resets.append(
                    {"parameter": name, "from": current, "to": value, "at": datetime.now(UTC).isoformat()}
                )
                changed = True
        except Exception as error:
            failures.append(f"{name}: {error}")
    if changed:
        time.sleep(args.reset_wait_seconds)
    if failures:
        raise RuntimeError("parameter reset failed: " + "; ".join(failures))


def load(args: argparse.Namespace, seconds: float, log: Path, seed: int) -> int:
    command = [*EXPERIMENTS, "aiops_experiments.loadgen", "--rps", str(args.rps)]
    command += ["--duration", str(seconds), "--seed", str(seed)]
    completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(completed.stdout + completed.stderr)
    return completed.returncode


def wait_terminal(conninfo: str, args: argparse.Namespace, log: Path) -> float:
    """미종료 조치 0건 + 최근 `--quiet-seconds` 새 알림 0건까지 부하 유지 (신호 확인에 트래픽 필요, 다음 장애와 상관 분리).

    반환 = 대기 초."""
    started = time.monotonic()
    while time.monotonic() - started < args.settle_max_seconds:
        with psycopg.connect(conninfo, autocommit=True) as connection:
            open_count, quiet = connection.execute(
                "SELECT (SELECT count(*) FROM remediation WHERE state NOT IN ('VERIFIED', 'PAGED')),"
                " COALESCE((SELECT max(received_at) FROM alert) < now() - make_interval(secs => %s), true)",
                (args.quiet_seconds,),
            ).fetchone()
        if open_count == 0 and quiet:
            break
        load(args, 10, log, seed=11)
    return time.monotonic() - started


def evaluate(
    monitor: dict[str, list[dict[str, Any]]],
    remediation: dict[str, list[dict[str, Any]]],
    faults: list[dict[str, Any]],
    grace: timedelta,
) -> dict[str, Any]:
    """장애 = 분류 결정의 대표(PAGE·AUTO_CLOSE·REMEDIATE) + CORRELATE 구성원. 장애 시작 = inject 단계 시작(주입 요청 시작)."""
    alerts = {row["alert_key"]: row for row in monitor["alerts"]}
    incidents = {row["incident_id"]: row for row in monitor["incidents"]}
    decisions = monitor["decisions"]
    windows = []
    for fault in faults:
        start = at(fault.get("inject_started")) or at(fault["injection_applied"])
        if start is None:
            continue
        end = at(fault["injection_removed"]) or at(fault["ended_at"]) or start
        windows.append((fault, start, end + grace))

    def window_of(onset: datetime | None) -> dict[str, Any] | None:
        if onset is None:
            return None
        return next((fault for fault, low, high in windows if low <= onset <= high), None)

    primaries = {
        d["incident_id"]: d for d in decisions if d["action"] in PRIMARY_ACTIONS and d["incident_id"]
    }
    groups: dict[str, list[dict[str, Any]]] = {key: [d] for key, d in primaries.items()}
    for d in decisions:
        if d["action"] == "CORRELATE" and d["correlated_to"] in groups:
            groups[d["correlated_to"]].append(d)
    deferred_pages = [d for d in decisions if d["action"] == "PAGE" and not d["incident_id"]]

    def member_alerts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        keys = [key for d in items for key in ((d["detail"] or {}).get("alerts") or [])]
        return [alerts[key] for key in keys if key in alerts]

    fault_runs: dict[str, str | None] = {}
    for key, items in groups.items():
        votes: dict[str, int] = {}
        for alert in member_alerts(items):
            fault = window_of(at(alert["onset"]))
            if fault:
                votes[fault["run_id"]] = votes.get(fault["run_id"], 0) + 1
        fault_runs[key] = max(votes, key=lambda run: votes[run]) if votes else None
    transitions: dict[str, list[dict[str, Any]]] = {}
    for row in remediation["transitions"]:
        transitions.setdefault(row["remediation_id"], []).append(row)
    remediations = []
    for row in remediation["remediations"]:
        steps = transitions.get(row["remediation_id"], [])
        executed = [t for t in steps if t["reason"] == "ACTION_EXECUTED"]
        remediations.append(
            {
                **row,
                "fault_run_id": fault_runs.get(row["incident_id"]),
                "pages": sum(1 for t in steps if t["to_state"] == "PAGED" and t["reason"] != "REJECTED"),
                "approvals": sum(1 for t in steps if t["reason"] in HUMAN_DECISIONS),
                "approval_requested_at": next(
                    (t["at"] for t in steps if t["to_state"] == "AWAITING_APPROVAL"), None
                ),
                "approved_at": next((t["at"] for t in steps if t["reason"] == "APPROVED"), None),
                "executed_at": executed[0]["at"] if executed else None,
                "action": (executed[0]["detail"] or {}).get("result") if executed else None,
                "triage_root_cause": next(
                    (
                        (t["detail"] or {}).get("triage_root_cause")
                        for t in steps
                        if t["to_state"] == "PROPOSED"
                    ),
                    None,
                ),
            }
        )

    per_fault = []
    for fault, start, _high in windows:
        mine = [key for key, run in fault_runs.items() if run == fault["run_id"]]
        my_deferred = [
            d for d in deferred_pages if (o := member_alerts([d])) and window_of(at(o[0]["onset"])) is fault
        ]
        actions = [r for r in remediations if r["fault_run_id"] == fault["run_id"]]
        triage_pages = sum(1 for key in mine if primaries[key]["action"] == "PAGE") + len(my_deferred)
        pages = triage_pages + sum(r["pages"] for r in actions)
        approvals = sum(r["approvals"] for r in actions)
        verified = sorted((r for r in actions if r["state"] == "VERIFIED"), key=lambda r: r["finished_at"])
        removed = at(fault["injection_removed"])
        detected = [
            at(incidents[d["incident_id"]]["detected_at"])
            for key in mine
            for d in groups[key]
            if d["incident_id"] in incidents
            and window_of(at(incidents[d["incident_id"]]["first_onset"])) is fault
        ]
        first_detected = min(detected, default=None)
        executed_at = at(verified[0]["executed_at"]) if verified else None
        harness_first = bool(removed and executed_at and executed_at > removed)
        validity_flags: list[str] = []
        mttr_seconds: float | None = None
        if verified and harness_first:
            validity_flags.append("mttr_action_after_removal")
        if verified and not harness_first:
            finished = at(verified[0]["finished_at"])
            if finished < start:
                validity_flags.append("mttr_invalid_prestart")
            elif removed and finished >= removed:
                validity_flags.append("mttr_after_harness_removal")
            else:
                mttr_seconds = (finished - start).total_seconds()
        if len(mine) + len(my_deferred) > 1:
            validity_flags.append("multiple_incidents")
        if any(
            at(incidents[d["incident_id"]]["first_onset"]) < start
            for key in mine
            for d in groups[key]
            if d["incident_id"] in incidents
        ):
            validity_flags.append("incident_before_fault_start")
        per_fault.append(
            {
                **fault,
                "fault_incidents": len(mine) + len(my_deferred),
                "member_decisions": sum(len(groups[key]) for key in mine),
                "root_causes": sorted(
                    {(primaries[key]["detail"] or {}).get("root_cause") or "" for key in mine}
                ),
                "remediations": [
                    {
                        key: r[key]
                        for key in (
                            "remediation_id",
                            "runbook",
                            "level",
                            "confidence",
                            "novelty",
                            "state",
                            "reason",
                            "signature",
                            "root_service",
                            "triage_root_cause",
                            "approval_requested_at",
                            "approved_at",
                            "executed_at",
                            "finished_at",
                            "action",
                        )
                    }
                    for r in actions
                ],
                "human_pages": pages,
                "human_approvals": approvals,
                "human_interventions": pages + approvals,
                "auto_resolved": bool(verified) and pages + approvals == 0,
                "mttd_seconds": (first_detected - start).total_seconds() if first_detected else None,
                "mttr_seconds": mttr_seconds,
                "validity_flags": validity_flags,
                "action_seconds_after_start": (executed_at - start).total_seconds() if executed_at else None,
                "harness_removed_before_action": harness_first,
                "wrong_actions": sum(
                    1 for r in actions if r["executed_at"] and r["root_service"] != fault["expected_service"]
                ),
            }
        )
    stray = [r for r in remediations if r["fault_run_id"] is None]
    count = len(per_fault)
    auto = sum(1 for f in per_fault if f["auto_resolved"])
    return {
        "faults": per_fault,
        "fault_count": count,
        "incidents_per_fault": [f["fault_incidents"] for f in per_fault],
        "validity_flags": sorted({flag for f in per_fault for flag in f["validity_flags"]}),
        "invalid_mttr_faults": sum(
            1
            for f in per_fault
            if {"mttr_invalid_prestart", "mttr_after_harness_removal"} & set(f["validity_flags"])
        ),
        "human_interventions_total": sum(f["human_interventions"] for f in per_fault),
        "auto_resolved": auto,
        "auto_resolved_ratio": auto / count if count else None,
        "wrong_automatic_actions": sum(f["wrong_actions"] for f in per_fault)
        + sum(1 for r in stray if r["executed_at"]),
        "unattributed_faults": [
            {"incident_id": key, "root_cause": (primaries[key]["detail"] or {}).get("root_cause")}
            for key, run in fault_runs.items()
            if run is None
        ],
        "unattributed_remediations": len(stray),
        "manual_baseline_interventions_per_fault": MANUAL_INTERVENTIONS_PER_FAULT,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    schema = "p8_" + re.sub(r"[^a-z0-9_]", "_", args.name.lower())
    out_dir = args.out.parent / f"{args.out.stem}-logs"
    if args.evaluate_only:
        faults = [fault_of_log(path) for path in sorted(out_dir.glob("fault-*.log"))]
        return write_result(args, schema, out_dir, faults, {})
    out_dir.mkdir(parents=True, exist_ok=True)
    schema_created = False
    watch = work = approver = None
    approver_started = False
    original = None
    resets: list[dict[str, Any]] = []
    faults: list[dict[str, Any]] = []
    waits: list[float] = []
    try:
        with connect() as admin:
            admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        schema_created = True
        with connect(schema=schema) as scoped:
            migrate(scoped)
        conninfo = make_conninfo(database_url(), options=f"-c search_path={schema}")
        env = {**os.environ, "INTELLIGENCE_DATABASE_URL": conninfo}
        started = datetime.now(UTC)
        trace_file = args.traces_dir / "traces.jsonl"
        reset_names = reset_parameter_names(args.reset_parameter, POOL_PARAMETER)
        original = {name: parameter(args.ssm_endpoint_url, name) for name in reset_names}
        watch = TrialService(
            "watch",
            [*INTEL, "monitor", "watch", "--prometheus-url", args.prometheus_url],
            env,
            out_dir / "watch.log",
        )
        work = TrialService(
            "work",
            [
                *INTEL,
                "monitor",
                "work",
                "--trace-file",
                str(trace_file),
                "--page-log",
                str(out_dir / "pages.jsonl"),
                "--runbooks",
                str(args.runbooks),
                "--prometheus-url",
                args.prometheus_url,
                "--approval-timeout-seconds",
                str(args.approval_timeout_seconds),
                "--evidence-window-seconds",
                str(args.evidence_window_seconds),
            ],
            env,
            out_dir / "work.log",
        )
        approver = Approver(conninfo, env, args.approval_delay_seconds, out_dir / "approvals.log")
        try:
            approver.start()
            approver_started = True
        finally:
            if getattr(approver, "ident", None) is not None:
                approver_started = True
        load_log = out_dir / "load.log"
        load(args, args.no_fault_seconds, load_log, seed=7)
        for index, source in enumerate(args.scenario):
            if index:
                reset_parameters(args, original, resets)
                load(args, args.gap_seconds, load_log, seed=13)
            scenario = trial_scenario(source, args, out_dir / f"scenario-{index + 1}.toml")
            faults.append(run_fault(scenario, args, out_dir / f"fault-{index + 1}.log"))
            waits.append(wait_terminal(conninfo, args, load_log))
        time.sleep(args.cooldown_seconds)
    finally:
        trial_error = sys.exception()
        cleanup_error: Exception | None = None
        processes: dict[str, Any] = {}
        actions = []
        if approver_started:
            actions.append(("approver", approver.stop))
        if watch is not None:
            actions.append(("watch", watch.stop))
        if work is not None:
            actions.append(("work", work.stop))
        if original is not None:
            actions.append(("parameter reset", lambda: reset_parameters(args, original, resets)))
        if schema_created:
            actions.append(("schema dump", lambda: dump_schema(schema, out_dir / "schema.dump")))
        for label, action in actions:
            try:
                result = action()
                if label in {"watch", "work"}:
                    processes[label] = result
            except Exception as error:
                if trial_error is None and cleanup_error is None:
                    cleanup_error = error
                else:
                    print(f"경고: {label} 실패 ({schema}): {error}", file=sys.stderr)
        if trial_error is None and cleanup_error is not None:
            raise cleanup_error
    run_info = {
        "started_at": started.isoformat(),
        "ended_at": datetime.now(UTC).isoformat(),
        "processes": processes,
        "approvals": approver.approved,
        "terminal_wait_seconds": waits,
        "parameter_original": original,
        "parameter_resets": resets,
    }
    (out_dir / "run-info.json").write_text(
        json.dumps(run_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return write_result(args, schema, out_dir, faults, run_info)


def dump_schema(schema: str, path: Path) -> None:
    """시험 스키마 전체를 pg_dump(-Fc)로 저장: 중단·실패 시험도 DB 상태 보존 (ADR-0077, 복구 시 export 한계 보완)."""
    if os.path.lexists(path):
        raise FileExistsError(f"스키마 dump 경로가 이미 존재: {path}")
    result = subprocess.run(
        [
            "docker",
            "exec",
            "aiops-intelligence-db-1",
            "pg_dump",
            "-U",
            "intelligence",
            "-d",
            "intelligence",
            "-n",
            schema,
            "-Fc",
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode == 0 and result.stdout:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=f".{path.name}.", delete=False
            ) as output:
                temporary_path = Path(output.name)
                output.write(result.stdout)
            os.link(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink()
    else:
        detail = result.stderr.decode(errors="replace")[:200]
        raise RuntimeError(
            f"스키마 dump 실패 ({schema}): pg_dump 종료 코드 {result.returncode}, "
            f"{'빈 dump' if not result.stdout else '불완전한 dump'}: {detail}"
        )


def write_result(
    args: argparse.Namespace,
    schema: str,
    out_dir: Path,
    faults: list[dict[str, Any]],
    run_info: dict[str, Any],
) -> int:
    env = {
        **os.environ,
        "INTELLIGENCE_DATABASE_URL": make_conninfo(database_url(), options=f"-c search_path={schema}"),
    }
    monitor_path, remediation_path = out_dir / "export.json", out_dir / "remediation.json"
    subprocess.run([*INTEL, "monitor", "export", "--out", str(monitor_path)], env=env, check=True)
    subprocess.run([*INTEL, "remediation", "export", "--out", str(remediation_path)], env=env, check=True)
    monitor = json.loads(monitor_path.read_text(encoding="utf-8"))
    remediation = json.loads(remediation_path.read_text(encoding="utf-8"))
    info_path = out_dir / "run-info.json"
    if not run_info and info_path.exists():
        run_info = json.loads(info_path.read_text(encoding="utf-8"))
    result = {
        "name": args.name,
        "schema": schema,
        **run_info,
        "settings": vars(args),
        "faults_input": faults,
        "metrics": evaluate(monitor, remediation, faults, timedelta(seconds=args.attribution_grace_seconds)),
        "exports": [str(monitor_path), str(remediation_path)],
    }
    text = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    args.out.write_text(text + "\n", encoding="utf-8")
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except psycopg.Error as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(3)
