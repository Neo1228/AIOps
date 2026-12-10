"""`monitor` 명령 구성 (Phase 7 감지·분류 자동화). `cli.py` 구성 루트의 하위 명령.

python -m incident_intelligence monitor watch [--prometheus-url URL] [--step-seconds 15] [--range-seconds 60] ...
python -m incident_intelligence monitor work [--owner ID] [--trace-file infra/otel/output/traces.jsonl] [--page-log P]
    [--settle-seconds 10] [--correlation-window-seconds 60] [--runbooks intelligence/runbooks/testbed.toml ...]
python -m incident_intelligence monitor export --out <path.json>

watch·work: SIGTERM·SIGINT 시 현재 주기 완료 후 종료, 종료 시 통계 JSON 1줄. 사람 명령 없이 감지 → Incident → 호출 결정.
"""

import argparse
import json
import signal
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TextIO

import psycopg

from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.alert_processing.application.work_queue import AlertWorker, WorkOutcome
from incident_intelligence.ingestion.domain.event import ObservationRun
from incident_intelligence.monitoring.adapters.postgres_monitoring_repository import (
    PostgresMonitoringRepository,
)
from incident_intelligence.monitoring.adapters.prometheus_http import PrometheusRangeSource
from incident_intelligence.monitoring.adapters.trace_tail import DEFAULT_BACKFILL_BYTES, TraceFileTail
from incident_intelligence.monitoring.application.live_evidence import LiveEvidence
from incident_intelligence.monitoring.application.triage_incidents import TriageIncidents
from incident_intelligence.monitoring.application.watch import Watch
from incident_intelligence.monitoring.domain.detection import DetectionSettings, Detector, Signal
from incident_intelligence.monitoring.domain.fault_correlation import CorrelationSettings
from incident_intelligence.monitoring.domain.triage import AutomationDecision
from incident_intelligence.ontology.domain.standard import standard_ontology
from incident_intelligence.persistence.database import connect
from incident_intelligence.remediation.adapters.postgres_remediation_repository import (
    PostgresRemediationRepository,
)
from incident_intelligence.remediation.adapters.prometheus_probe import PrometheusSignalProbe
from incident_intelligence.remediation.adapters.runbook_catalog import load_catalog, ontology_findings
from incident_intelligence.remediation.adapters.target_actions import TargetActions
from incident_intelligence.remediation.application.run_remediation import (
    DEFAULT_EVIDENCE_WINDOW,
    RunRemediation,
)
from incident_intelligence.remediation.domain.remediation import Remediation, Transition

# 저장소 루트 기준 Collector 출력 (infra/compose.yaml bind mount)
DEFAULT_TRACE_FILE = Path(__file__).resolve().parents[3] / "infra" / "otel" / "output" / "traces.jsonl"
DEFAULT_PROMETHEUS_URL = "http://127.0.0.1:19090"
DEFAULT_SETTINGS = DetectionSettings()


def add_monitor_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    monitor = commands.add_parser("monitor", help="감지·분류 자동화: 상시 감시자, 분석 Worker, 결과 내보내기")
    monitor_commands = monitor.add_subparsers(dest="monitor_command", required=True)
    watch = monitor_commands.add_parser(
        "watch", help="Prometheus 주기 조회 → 이상 감지 → 알림 큐(PostgreSQL)"
    )
    watch.add_argument("--prometheus-url", default=DEFAULT_PROMETHEUS_URL)
    watch.add_argument("--step-seconds", type=float, default=15.0, help="평가 간격 (Prometheus scrape 간격)")
    watch.add_argument("--range-seconds", type=int, default=60, help="표본 집계 구간")
    watch.add_argument("--delay-seconds", type=float, default=5.0, help="평가 시각 지연 (scrape 반영 여유)")
    watch.add_argument("--history-seconds", type=float, default=300.0, help="시작 시 기준선 산정 구간(초)")
    watch.add_argument("--min-windows", type=int, default=DEFAULT_SETTINGS.min_windows)
    watch.add_argument("--clear-windows", type=int, default=DEFAULT_SETTINGS.clear_windows)
    watch.add_argument("--baseline-windows", type=int, default=DEFAULT_SETTINGS.baseline_windows)
    watch.add_argument("--min-baseline", type=int, default=DEFAULT_SETTINGS.min_baseline)
    watch.add_argument("--run-id", help="감시 Event 수집 단위 (기본 watch-<시작 시각>)")
    watch.add_argument(
        "--signal",
        action="append",
        choices=[item.value for item in Signal],
        help="감시 신호 한정 (반복 지정, 기본 전부)",
    )
    work = monitor_commands.add_parser(
        "work", help="알림 그룹 Worker + 실시간 trace 근거 + 근거 기반 판정(a7) + 자동 분류·사람 호출"
    )
    work.add_argument("--owner", default="monitor-worker", help="lease 소유자 ID")
    work.add_argument("--trace-file", type=Path, default=DEFAULT_TRACE_FILE)
    work.add_argument("--trace-backfill-bytes", type=int, default=DEFAULT_BACKFILL_BYTES)
    work.add_argument("--lookback-seconds", type=float, default=30.0, help="onset 이전 trace 포함 구간")
    work.add_argument("--lease-seconds", type=float, default=60.0)
    work.add_argument("--poll-interval", type=float, default=0.5)
    work.add_argument("--triage-interval", type=float, default=5.0, help="분석 없어도 분류 재확인 간격")
    work.add_argument("--page-log", type=Path, help="사람 호출·승인 요청 JSONL 추가 기록")
    work.add_argument(
        "--settle-seconds", type=float, default=10.0, help="새 장애 결정 전 동시 감지 Incident 대기"
    )
    work.add_argument(
        "--correlation-window-seconds", type=float, default=60.0, help="장애 상관 시간 겹침 범위"
    )
    work.add_argument("--runbooks", type=Path, help="runbook 목록 TOML. 지정 시 조치 자동화")
    work.add_argument("--prometheus-url", default=DEFAULT_PROMETHEUS_URL, help="조치 확인 신호 조회")
    work.add_argument("--verify-range-seconds", type=int, default=30, help="조치 확인 신호 집계 구간")
    work.add_argument(
        "--approval-timeout-seconds", type=float, default=300.0, help="승인 대기 상한 → 사람 호출"
    )
    work.add_argument(
        "--evidence-window-seconds",
        type=float,
        default=DEFAULT_EVIDENCE_WINDOW.total_seconds(),
        help="근거 부족 장애의 조치 계획 보류 상한 (기본 = DEFAULT_EVIDENCE_WINDOW)",
    )
    work.add_argument(
        "--resolution-window-seconds",
        type=float,
        default=120.0,
        help="조치 없는 원인의 자기 해소 확인 상한 (호출 전 신호 정상 재확인)",
    )
    export = monitor_commands.add_parser("export", help="감지 알림·Incident·분류 결정 JSON (측정 입력)")
    export.add_argument("--out", type=Path, required=True)


def run_monitor(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    match args.monitor_command:
        case "watch":
            return _watch(args, connection, out)
        case "work":
            return _work(args, connection, out)
        case "export":
            document = PostgresMonitoringRepository(connection).export()
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            counts = {name: len(rows) for name, rows in document.items()}
            print(f"wrote {args.out} {json.dumps(counts)}", file=out)
            return 0
    raise AssertionError(args.monitor_command)


def _stopping() -> tuple[list[int], Callable[[], None]]:
    stopping: list[int] = []
    previous = {
        signum: signal.signal(signum, lambda received, _frame: stopping.append(received))
        for signum in (signal.SIGTERM, signal.SIGINT)
    }

    def restore() -> None:
        for signum, handler in previous.items():
            signal.signal(signum, handler)

    return stopping, restore


def _reconnect(
    connection: psycopg.Connection,
    stopping: list[int],
    attempts: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0, 10.0),
    factory: Callable[[], psycopg.Connection] = connect,
) -> psycopg.Connection | None:
    """DB 연결 끊김 후 재연결 (지수 백오프). 종료 신호·재시도 소진 = None.

    `watch`·`work`는 DB 일시 단절로 프로세스가 끝나면 감지·분류 공백이 생긴다. 주기 실행 안에서 재연결해
    같은 run_id로 이어간다 (감지 기준선은 재학습).
    """
    try:
        connection.close()
    except Exception:  # 이미 닫힌 연결
        pass
    for wait in attempts:
        if stopping:
            return None
        _sleep(wait, stopping)
        try:
            return factory()
        except psycopg.OperationalError as error:
            print(f"reconnect failed: {error}", file=sys.stderr, flush=True)
    return None


def _sleep(seconds: float, stopping: list[int]) -> None:
    deadline = time.monotonic() + seconds
    while not stopping and time.monotonic() < deadline:
        time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))


def _watch(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    started = datetime.now(UTC)
    run = ObservationRun(args.run_id or f"watch-{started:%Y%m%dT%H%M%SZ}", started, None)
    metrics = PrometheusRangeSource(args.prometheus_url, args.range_seconds)
    settings = DetectionSettings(
        args.min_windows, args.clear_windows, args.baseline_windows, args.min_baseline
    )
    step = timedelta(seconds=args.step_seconds)
    signals = [Signal(value) for value in args.signal] if args.signal else list(Signal)
    original = connection

    def make_watch(current: psycopg.Connection) -> Watch:
        return Watch(
            metrics,
            PostgresMonitoringRepository(current),
            QueuedIngest(PostgresAlertRepository(current), backlog_limit=None),
            run,
            step,
            timedelta(seconds=args.history_seconds),
            Detector(settings),
            signals=signals,
            series_of=metrics.series_of,
            delay=timedelta(seconds=args.delay_seconds),
        )

    watch = make_watch(connection)
    stopping, restore = _stopping()
    print(f"ready watch run_id={run.run_id}", file=out, flush=True)
    try:
        while not stopping:
            try:
                for anomaly in watch.tick():
                    record = {
                        "alert": anomaly.alert_key,
                        "family": anomaly.family.value,
                        "value": anomaly.value,
                        "baseline": anomaly.baseline,
                        "threshold": anomaly.threshold,
                        "detected_at": anomaly.detected_at.isoformat(),
                    }
                    print(json.dumps(record), file=out, flush=True)
            except psycopg.OperationalError as error:
                print(f"watch: DB 연결 끊김 ({error}) — 재연결", file=sys.stderr, flush=True)
                reconnected = _reconnect(connection, stopping)
                if reconnected is None:
                    break
                connection, watch = reconnected, make_watch(reconnected)
            except (OSError, ConnectionError, ValueError) as error:
                print(f"watch tick failed: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
            # 다음 평가 = step 경계 + delay (평가 끝 시각 = 그 step 경계)
            _sleep(args.step_seconds - ((time.time() - args.delay_seconds) % args.step_seconds), stopping)
    finally:
        restore()
        if connection is not original:
            connection.close()
    stats = watch.stats
    summary = {"run_id": run.run_id, "ticks": stats.ticks, "samples": stats.samples}
    print(
        json.dumps({**summary, "failures": stats.failures, "outcomes": dict(stats.outcomes)}),
        file=out,
        flush=True,
    )
    return 0


def _work(args: argparse.Namespace, connection: psycopg.Connection, out: TextIO) -> int:
    traces = TraceFileTail(args.trace_file, backfill_bytes=args.trace_backfill_bytes)

    def page(decision: AutomationDecision) -> None:
        record = {
            "page": decision.subject,
            "reason": decision.reason,
            "signature": decision.signature,
            "group_key": decision.group_key,
            "decided_at": decision.decided_at.isoformat(),
            "detail": dict(decision.detail),
        }
        line = json.dumps(record, ensure_ascii=False)
        print(line, file=out, flush=True)
        if args.page_log is not None:
            with args.page_log.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    original = connection

    def build(
        current: psycopg.Connection,
    ) -> tuple[AlertWorker, TriageIncidents, RunRemediation | None]:
        alerts = PostgresAlertRepository(current)
        monitoring = PostgresMonitoringRepository(current)
        evidence = LiveEvidence(monitoring, traces, lookback=timedelta(seconds=args.lookback_seconds))
        worker = AlertWorker(
            alerts, AnalyzeGroup(alerts, evidence), args.owner, lease=timedelta(seconds=args.lease_seconds)
        )
        remediation = _remediation_loop(args, current, out) if args.runbooks is not None else None
        triage = TriageIncidents(
            monitoring,
            page,
            settings=CorrelationSettings(
                timedelta(seconds=args.correlation_window_seconds), timedelta(seconds=args.settle_seconds)
            ),
            remediate=remediation is not None,
        )
        return worker, triage, remediation

    worker, triage, remediation = build(connection)
    counts: Counter[str] = Counter()
    stopping, restore = _stopping()
    print(f"ready monitor-work {args.owner} trace_file={args.trace_file}", file=out, flush=True)
    last_triage = 0.0

    def rebuild() -> bool:
        nonlocal connection, worker, triage, remediation, last_triage
        reconnected = _reconnect(connection, stopping)
        if reconnected is None:
            return False
        connection = reconnected
        worker, triage, remediation = build(connection)
        last_triage = 0.0
        return True

    try:
        while not stopping:
            try:
                outcome = worker.run_once()
                if outcome is WorkOutcome.DONE or time.monotonic() - last_triage >= args.triage_interval:
                    for decision in triage.run():
                        counts[decision.action.value] += 1
                    if remediation is not None:
                        try:
                            for transition in remediation.run():
                                counts[f"remediation_{transition.to_state.value}"] += 1
                        except (OSError, ValueError) as error:
                            print(
                                f"remediation failed: {type(error).__name__}: {error}",
                                file=sys.stderr,
                                flush=True,
                            )
                    last_triage = time.monotonic()
                if outcome is WorkOutcome.IDLE:
                    _sleep(args.poll_interval, stopping)
            except psycopg.OperationalError as error:
                print(f"work: DB 연결 끊김 ({error}) — 재연결", file=sys.stderr, flush=True)
                if not rebuild():
                    break
    finally:
        restore()
        if connection is not original:
            connection.close()
    summary = {"owner": args.owner, "outcomes": dict(worker.stats.outcomes), "decisions": dict(counts)}
    print(json.dumps(summary), file=out, flush=True)
    return 0


def _remediation_loop(
    args: argparse.Namespace, connection: psycopg.Connection, out: TextIO
) -> RunRemediation:
    catalog = load_catalog(args.runbooks)
    for finding in ontology_findings(
        catalog, standard_ontology()
    ):  # 경고만: runbook 선택·실행 규칙 불변 (ADR-0078)
        print(f"runbook-ontology-warning: {finding}", file=sys.stderr, flush=True)

    def notify(remediation: Remediation, transition: Transition) -> None:
        record = {
            "kind": "approval_request" if transition.requests_approval else "page",
            "remediation_id": str(remediation.remediation_id),
            "incident_id": str(remediation.incident_id),
            "state": transition.to_state.value,
            "reason": transition.reason.value,
            "level": f"L{int(remediation.level)}",
            "runbook": remediation.runbook,
            "signature": remediation.signature,
            "at": transition.at.isoformat(),
            "detail": dict(transition.detail),
        }
        line = json.dumps(record, ensure_ascii=False)
        print(line, file=out, flush=True)
        if args.page_log is not None:
            with args.page_log.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    return RunRemediation(
        PostgresRemediationRepository(connection),
        catalog,
        TargetActions(catalog.endpoints),
        PrometheusSignalProbe(args.prometheus_url, args.verify_range_seconds),
        notify,
        approval_timeout=timedelta(seconds=args.approval_timeout_seconds),
        evidence_window=timedelta(seconds=args.evidence_window_seconds),
        resolution_window=timedelta(seconds=args.resolution_window_seconds),
    )
