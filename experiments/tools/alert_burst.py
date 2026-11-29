"""알림 폭증 재생기와 E1(동기 분석)·E2(PostgreSQL 큐) 처리 측정 (P5-01~P5-05, EXP-0011).

재생기 (P5-01): 원본 스키마(기본 public)의 저장된 오류 Event를 실행 시작 순으로 골라 알림으로 재생.
- 멱등 키 `alert_key` = `<run_id>/<source>` (원본 Event 위치), 그룹 키 = a2 지문 + 고정 시간 창 (정답 미사용)
- 순서: 발생 시각 순 + 위치 지터(`--shuffle-window` 칸 안 뒤섞임), 중복: 고유 알림의 `--duplicate-ratio` 비율을
  `--duplicate-spread` 칸 안 뒤에 한 번 더 전송, 속도: `--rate` 건/s 고정 간격 (open loop)

수신 서버 모형: `--server-processes` 개 프로세스(요청 1건씩 동기 처리, gunicorn sync worker 대응) + 대기열 상한
`--server-queue`. 대기열 초과 = 즉시 거절(503), 응답 대기 `--client-timeout` 초과 = timeout. 발신 측은 거절·timeout·
REJECTED(429)·오류에 지수 지연 재시도(`--max-send-attempts`), 상한 도달 = 포기(유실).
- E1 `--mode sync`: 수신 요청 안에서 알림 저장 + 그룹 분석(요청 알림 판정)
- E2 `--mode queue`: 수신 = 적체 상한 확인 + 알림 저장(멱등) + 그룹 작업 등록. `--workers` 개 Worker 프로세스
  (`incident_intelligence alerts work`)가 `FOR UPDATE SKIP LOCKED`·lease로 그룹 분석

시나리오마다 새 스키마(`p5_<이름>`) 생성 → 마이그레이션 → 원본 run의 observation_run·event·event_evidence 복사.
측정: 유실, 중복 분석, 그룹당 분석 수, 처리 지연(최초 전송 → 판정 저장) p50/p95, 적체 시계열, DB CPU(docker stats)·
commit TPS·Lock 대기·SELECT 1 왕복 지연. 결과 JSON 1개 (`--out`).

사용 (저장소 루트, 선행: intelligence-db localhost:5433 기동, 원본 스키마에 ingest·collect-evidence 완료):
  uv run --project intelligence python experiments/tools/alert_burst.py --name e2-r200 --mode queue --rate 200 \
      --out experiments/runs/p5/e2-r200.json
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import queue
import random
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ingest_alerts import (
    BacklogGauge,
    QueuedIngest,
    SyncIngest,
)
from incident_intelligence.alert_processing.domain.alert import Alert, IngestOutcome
from incident_intelligence.evidence.adapters.postgres_evidence_repository import PostgresEvidenceRepository
from incident_intelligence.ingestion.adapters.postgres_event_repository import PostgresEventRepository
from incident_intelligence.ingestion.domain.event import Event
from incident_intelligence.persistence.database import connect, database_url
from incident_intelligence.persistence.schema_migrator import migrate
from psycopg import sql
from psycopg.conninfo import make_conninfo

SCHEMA_PREFIX = "p5_"
COPIED_TABLES = ("observation_run", "event", "event_evidence")
DB_CONTAINER = "aiops-intelligence-db-1"
SAMPLE_INTERVAL = 0.5
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# --- 수신 서버 프로세스 (spawn 자식) ---

_handler: Any = None


def _init_server(
    conninfo: str, mode: str, window_seconds: float, group_wait_ms: float, backlog_limit: int
) -> None:
    global _handler
    connection = psycopg.connect(conninfo, autocommit=True)
    repository = PostgresAlertRepository(connection)
    window = timedelta(seconds=window_seconds)
    if mode == "sync":
        analyze = AnalyzeGroup(repository, PostgresEvidenceRepository(connection))
        _handler = SyncIngest(repository, analyze, window=window, worker=f"server-{os.getpid()}")
    else:
        _handler = QueuedIngest(
            repository,
            backlog_limit if backlog_limit > 0 else None,
            BacklogGauge(),
            window=window,
            group_wait=timedelta(milliseconds=group_wait_ms),
        )


def _serve(alert: Alert) -> str:
    return _handler.ingest(alert).value


class BoundedServer:
    """처리 프로세스 N + 대기열 상한. submit None = 대기열 초과 거절(503)."""

    def __init__(self, processes: int, queue_limit: int, initargs: tuple[Any, ...]) -> None:
        import multiprocessing

        self._pool = ProcessPoolExecutor(
            processes,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_init_server,
            initargs=initargs,
        )
        self._capacity = processes + queue_limit
        self._lock = threading.Lock()
        self.inflight = 0
        # 자식 프로세스 기동·연결 확인
        list(self._pool.map(_noop, range(processes * 2)))

    def submit(self, alert: Alert) -> Future[str] | None:
        with self._lock:
            if self.inflight >= self._capacity:
                return None
            self.inflight += 1
        future = self._pool.submit(_serve, alert)
        future.add_done_callback(self._release)
        return future

    def _release(self, _future: Future[str]) -> None:
        with self._lock:
            self.inflight -= 1

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=False)


def _noop(_value: int) -> int:
    return os.getpid()


# --- 재생 계획 (P5-01) ---


@dataclass
class Send:
    index: int
    alert_key: str
    event: Event
    duplicate: bool
    scheduled: float = 0.0
    attempts: int = 0
    first_attempt: float | None = None
    first_sent_at: datetime | None = None
    outcomes: list[str] = field(default_factory=list)
    final: str | None = None
    acked: float | None = None
    pending_attempt: int = 0


def replay_plan(events: list[Event], args: argparse.Namespace) -> list[Send]:
    rng = random.Random(args.seed)
    ordered = sorted(events, key=lambda event: (event.observed_at, event.source))
    keyed: list[tuple[float, int, Event, bool]] = []
    for position, event in enumerate(ordered):
        keyed.append((position + rng.uniform(0, args.shuffle_window), position, event, False))
    for position in sorted(rng.sample(range(len(ordered)), round(len(ordered) * args.duplicate_ratio))):
        keyed.append((position + rng.uniform(1, args.duplicate_spread), position, ordered[position], True))
    keyed.sort(key=lambda item: (item[0], item[1], item[3]))
    return [
        Send(index, f"{event.run_id}/{event.source}", event, duplicate)
        for index, (_, _, event, duplicate) in enumerate(keyed)
    ]


# --- 발신 측 (open loop + 재시도) ---


class Sender:
    def __init__(self, server: BoundedServer, sends: list[Send], args: argparse.Namespace) -> None:
        self._server = server
        self._sends = sends
        self._args = args
        self._rng = random.Random(args.seed + 1)
        self._events: queue.Queue[tuple[str, Send, int, Future[str] | None]] = queue.Queue()
        self._heap: list[tuple[float, int, str, Send, int]] = []
        self._seq = 0
        self.attempt_outcomes: Counter[str] = Counter()
        self.late_completions: Counter[str] = Counter()
        self.done = 0

    def run(self, started: float) -> None:
        interval = 1.0 / self._args.rate
        for send in self._sends:
            send.scheduled = started + send.index * interval
            self._push(send.scheduled, "attempt", send, 0)
        total = len(self._sends)
        while self.done < total:
            timeout = max(0.0, self._heap[0][0] - time.monotonic()) if self._heap else 0.5
            try:
                kind, send, attempt, future = self._events.get(timeout=timeout)
                self._complete(send, attempt, future)
            except queue.Empty:
                pass
            now = time.monotonic()
            while self._heap and self._heap[0][0] <= now:
                _, _, kind, send, attempt = heapq.heappop(self._heap)
                if kind == "attempt":
                    self._attempt(send)
                elif send.final is None and send.pending_attempt == attempt:
                    self._fail(send, "TIMEOUT")

    def _push(self, at: float, kind: str, send: Send, attempt: int) -> None:
        self._seq += 1
        heapq.heappush(self._heap, (at, self._seq, kind, send, attempt))

    def _attempt(self, send: Send) -> None:
        send.attempts += 1
        now = time.monotonic()
        if send.first_attempt is None:
            send.first_attempt = now
            send.first_sent_at = datetime.now(UTC)
        alert = Alert(send.alert_key, send.event, send.first_sent_at)
        future = self._server.submit(alert)
        if future is None:
            self._fail(send, "OVERLOADED")
            return
        attempt = send.attempts
        send.pending_attempt = attempt
        future.add_done_callback(lambda done: self._events.put(("done", send, attempt, done)))
        self._push(now + self._args.client_timeout, "timeout", send, attempt)

    def _complete(self, send: Send, attempt: int, future: Future[str] | None) -> None:
        assert future is not None
        error = future.exception()
        outcome = f"ERROR:{type(error).__name__}" if error else future.result()
        if send.final is not None or send.pending_attempt != attempt:
            # 발신 측 timeout 이후 서버 처리 완료 (응답 유실, E1에서 재분석 원인)
            self.late_completions[outcome] += 1
            return
        send.pending_attempt = 0
        if outcome in (IngestOutcome.ACCEPTED.value, IngestOutcome.DUPLICATE.value):
            self.attempt_outcomes[outcome] += 1
            send.outcomes.append(outcome)
            send.final = outcome
            send.acked = time.monotonic()
            self.done += 1
            return
        self._fail(send, outcome)

    def _fail(self, send: Send, outcome: str) -> None:
        self.attempt_outcomes[outcome] += 1
        send.outcomes.append(outcome)
        send.pending_attempt = 0
        if send.attempts >= self._args.max_send_attempts:
            send.final = "GAVE_UP"
            self.done += 1
            return
        delay = min(self._args.retry_base * 2 ** (send.attempts - 1), self._args.retry_cap)
        self._push(time.monotonic() + delay / 2 + self._rng.uniform(0, delay / 2), "attempt", send, 0)


# --- 관측 (적체·DB 부하) ---


class Sampler:
    def __init__(self, conninfo: str, server: BoundedServer, sender: Sender, sends: list[Send]) -> None:
        self._connection = psycopg.connect(conninfo, autocommit=True)
        self._server = server
        self._sender = sender
        self._sends = sends
        self._stop = threading.Event()
        self.series: list[dict[str, Any]] = []
        self.probe_ms: list[float] = []
        self.cpu: list[tuple[float, float]] = []
        self._started = time.monotonic()
        self._threads = [threading.Thread(target=self._sample, daemon=True)]
        self._docker: subprocess.Popen[str] | None = None

    def start(self, container: str | None) -> None:
        if container:
            self._docker = subprocess.Popen(
                ["docker", "stats", "--format", "{{.Name}} {{.CPUPerc}}", container],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            self._threads.append(threading.Thread(target=self._read_docker, args=(container,), daemon=True))
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._docker:
            self._docker.terminate()
            self._docker.wait()
        for thread in self._threads:
            thread.join(timeout=5)
        self._connection.close()

    def _read_docker(self, container: str) -> None:
        assert self._docker is not None and self._docker.stdout is not None
        for line in self._docker.stdout:
            for part in ANSI.sub("\n", line).splitlines():
                match = re.match(rf"\s*{re.escape(container)}\s+([\d.]+)%", part)
                if match:
                    self.cpu.append((round(time.monotonic() - self._started, 2), float(match.group(1))))

    def _sample(self) -> None:
        commits_before: tuple[float, int] | None = None
        while not self._stop.wait(SAMPLE_INTERVAL):
            probe = time.perf_counter()
            self._connection.execute("SELECT 1").fetchone()
            self.probe_ms.append((time.perf_counter() - probe) * 1000.0)
            unjudged = self._connection.execute(
                "SELECT count(*) FROM alert a WHERE NOT EXISTS "
                "(SELECT 1 FROM alert_judgment j WHERE j.alert_key = a.alert_key)"
            ).fetchone()[0]
            jobs = dict(
                self._connection.execute("SELECT status, count(*) FROM alert_group_job GROUP BY 1").fetchall()
            )
            lock_waits = self._connection.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
            ).fetchone()[0]
            commits = self._connection.execute(
                "SELECT xact_commit FROM pg_stat_database WHERE datname = current_database()"
            ).fetchone()[0]
            now = time.monotonic()
            tps = None
            if commits_before is not None:
                tps = round((commits - commits_before[1]) / (now - commits_before[0]), 1)
            commits_before = (now, commits)
            self.series.append(
                {
                    "t": round(now - self._started, 2),
                    "unjudged_alerts": unjudged,
                    "jobs": jobs,
                    "server_inflight": self._server.inflight,
                    "client_outstanding": sum(
                        1 for send in self._sends if send.first_attempt and not send.final
                    ),
                    "lock_waits": lock_waits,
                    "commit_tps": tps,
                    "commits": commits,
                }
            )


# --- Worker 프로세스 (E2) ---


@dataclass
class WorkerProcess:
    owner: str
    process: subprocess.Popen[str]
    lines: list[tuple[float, str]] = field(default_factory=list)
    ready: threading.Event = field(default_factory=threading.Event)
    exited_at: float | None = None

    def read(self, started: float) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.lines.append((time.monotonic() - started, line.rstrip("\n")))
            if line.startswith("ready "):
                self.ready.set()
        self.process.wait()
        self.exited_at = time.monotonic() - started
        self.ready.set()

    def summary(self) -> dict[str, Any] | None:
        for _, line in reversed(self.lines):
            if line.startswith("{"):
                return json.loads(line)
        return None


def start_workers(
    conninfo: str,
    count: int,
    args: argparse.Namespace,
    started: float,
    prefix: str,
    extra: dict[str, list[str]],
) -> list[WorkerProcess]:
    env = {**os.environ, "INTELLIGENCE_DATABASE_URL": conninfo, "PYTHONUNBUFFERED": "1"}
    workers: list[WorkerProcess] = []
    for number in range(1, count + 1):
        owner = f"{prefix}{number}"
        command = [
            sys.executable,
            "-m",
            "incident_intelligence",
            "alerts",
            "work",
            "--owner",
            owner,
            "--lease-seconds",
            str(args.lease_seconds),
            "--max-attempts",
            str(args.max_attempts),
            "--poll-interval",
            str(args.poll_interval),
            *extra.get(owner, []),
        ]
        process = subprocess.Popen(
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        worker = WorkerProcess(owner, process)
        threading.Thread(target=worker.read, args=(started,), daemon=True).start()
        workers.append(worker)
    for worker in workers:
        if not worker.ready.wait(30) or worker.process.poll() is not None:
            raise RuntimeError(f"Worker {worker.owner} 기동 실패: {worker.lines[-5:]}")
    return workers


def stop_workers(workers: list[WorkerProcess]) -> None:
    for worker in workers:
        if worker.process.poll() is None:
            worker.process.send_signal(signal.SIGTERM)
    for worker in workers:
        try:
            worker.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            worker.process.kill()
    time.sleep(0.2)


# --- 준비·집계 ---


def prepare(args: argparse.Namespace) -> tuple[str, list[Event]]:
    schema = f"{SCHEMA_PREFIX}{args.name.replace('-', '_')}"
    with connect() as admin:
        exists = admin.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (schema,)).fetchone()
        if exists and not args.replace:
            raise SystemExit(f"스키마 {schema} 존재. 다른 --name 또는 --replace")
        if exists:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    with connect(schema=schema) as scoped:
        migrate(scoped)
    with connect(schema=args.source_schema) as source:
        repository = PostgresEventRepository(source)
        chosen: list[str] = []
        total = 0
        for run in repository.list_runs():
            if total >= args.alerts:
                break
            count = source.execute("SELECT count(*) FROM event WHERE run_id = %s", (run.run_id,)).fetchone()[
                0
            ]
            if count:
                chosen.append(run.run_id)
                total += count
    with connect(schema=schema) as scoped:
        for table in COPIED_TABLES:
            scoped.execute(
                sql.SQL("INSERT INTO {} SELECT * FROM {}.{} WHERE run_id = ANY(%s)").format(
                    sql.Identifier(table), sql.Identifier(args.source_schema), sql.Identifier(table)
                ),
                (chosen,),
            )
        events = [event for run_id in chosen for event in PostgresEventRepository(scoped).list_events(run_id)]
    return schema, events


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))], 2)


def distribution(values: list[float]) -> dict[str, Any]:
    return {
        "n": len(values),
        "p50": percentile(values, 0.5),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "max": round(max(values), 2) if values else None,
        "mean": round(statistics.fmean(values), 2) if values else None,
    }


def collect(connection: psycopg.Connection, sends: list[Send]) -> dict[str, Any]:
    unique = {send.alert_key for send in sends}
    one = lambda query: connection.execute(query).fetchone()[0]  # noqa: E731
    stored = one("SELECT count(*) FROM alert")
    judged = one("SELECT count(*) FROM alert_judgment")
    per_group = connection.execute(
        """
        SELECT a.group_key, count(x.analysis_id) FILTER (WHERE x.kind = 'FULL'),
            count(x.analysis_id) FILTER (WHERE x.kind = 'ATTACH')
        FROM (SELECT DISTINCT group_key FROM alert) a LEFT JOIN alert_analysis x ON x.group_key = a.group_key
        GROUP BY a.group_key
        """
    ).fetchall()
    full = [row[1] for row in per_group]
    repeated_triggers = one(
        "SELECT count(*) FROM (SELECT trigger_alert_key FROM alert_analysis WHERE trigger_alert_key IS NOT NULL "
        "GROUP BY 1 HAVING count(*) > 1) t"
    )
    latency = [
        row[0]
        for row in connection.execute(
            "SELECT (extract(epoch FROM j.judged_at - a.first_sent_at) * 1000)::float8 FROM alert_judgment j "
            "JOIN alert a ON a.alert_key = j.alert_key WHERE a.first_sent_at IS NOT NULL"
        ).fetchall()
    ]
    analysis_ms = [
        row[0] for row in connection.execute("SELECT processing_ms FROM alert_analysis").fetchall()
    ]
    return {
        "alerts": {
            "unique_sent": len(unique),
            "stored": stored,
            "judged": judged,
            "lost": len(unique) - judged,
            "lost_not_stored": len(unique) - stored,
            "duplicate_judgments": judged - one("SELECT count(DISTINCT alert_key) FROM alert_judgment"),
        },
        "analyses": {
            "groups": len(per_group),
            "full": sum(full),
            "attach": sum(row[2] for row in per_group),
            "duplicate": sum(max(0, value - 1) for value in full),
            "groups_without_analysis": sum(1 for value in full if value == 0),
            "per_group_full": dict(sorted(Counter(full).items())),
            "per_group_full_max": max(full) if full else 0,
            "alerts_analyzed_more_than_once": repeated_triggers,
            "attempt_max": one("SELECT coalesce(max(attempt), 0) FROM alert_analysis"),
            "processing_ms": distribution(analysis_ms),
        },
        "incidents": {
            "count": one("SELECT count(*) FROM alert_incident"),
            "decisions": dict(
                connection.execute("SELECT decision, count(*) FROM alert_judgment GROUP BY 1").fetchall()
            ),
        },
        "latency_ms": distribution(latency),
        "jobs": dict(
            connection.execute("SELECT status, count(*) FROM alert_group_job GROUP BY 1").fetchall()
        ),
        "dead_letters": {
            "total": one("SELECT count(*) FROM alert_dead_letter"),
            "unprocessed": one("SELECT count(*) FROM alert_dead_letter WHERE reprocessed_at IS NULL"),
        },
    }


def drain(connection: psycopg.Connection, server: BoundedServer, mode: str, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if server.inflight == 0:
            if mode == "sync":
                return True
            active = connection.execute(
                "SELECT count(*) FROM alert_group_job WHERE status IN ('PENDING', 'RUNNING')"
            ).fetchone()[0]
            if active == 0:
                return True
        time.sleep(0.1)
    return False


def worker_report(workers: list[WorkerProcess]) -> list[dict[str, Any]]:
    report = []
    for worker in workers:
        summary = worker.summary() or {}
        report.append(
            {
                "owner": worker.owner,
                "exit_code": worker.process.returncode,
                "exited_at_s": round(worker.exited_at, 2) if worker.exited_at else None,
                "outcomes": summary.get("outcomes"),
                "recovered": summary.get("recovered"),
                "write_failures": summary.get("write_failures"),
                "claim_ms": distribution(summary.get("claim_ms", [])),
                "analysis_ms": distribution(summary.get("analysis_ms", [])),
                "kills": [{"t": t, "line": line} for t, line in worker.lines if line.startswith("killed ")],
            }
        )
    return report


def kill_recovery(
    connection: psycopg.Connection, workers: list[WorkerProcess], started_wall: datetime, started: float
) -> list[dict[str, Any]]:
    """강제 종료 그룹: 종료 시각 → 다른 Worker의 그 그룹 분석 완료까지 시간, 그룹 분석·판정 중복 여부."""
    recoveries = []
    for worker in workers:
        for t, line in worker.lines:
            if not line.startswith("killed "):
                continue
            group_key = line.split()[1]
            rows = connection.execute(
                "SELECT kind, attempt, worker, finished_at FROM alert_analysis WHERE group_key = %s ORDER BY finished_at",
                (group_key,),
            ).fetchall()
            killed_at = started_wall + timedelta(seconds=t)
            after = [row for row in rows if row[3] > killed_at]
            recoveries.append(
                {
                    "killed_worker": worker.owner,
                    "group_key": group_key,
                    "killed_at_s": round(t, 2),
                    "analyses": [
                        {
                            "kind": row[0],
                            "attempt": row[1],
                            "worker": row[2],
                            "finished_s": round((row[3] - started_wall).total_seconds(), 2),
                        }
                        for row in rows
                    ],
                    "recovery_s": round((after[0][3] - killed_at).total_seconds(), 2) if after else None,
                }
            )
    return recoveries


def run(args: argparse.Namespace) -> dict[str, Any]:
    schema, events = prepare(args)
    conninfo = make_conninfo(database_url(), options=f"-c search_path={schema}")
    sends = replay_plan(events, args)
    print(f"[{args.name}] schema={schema} unique={len(events)} sends={len(sends)}", file=sys.stderr)
    server = BoundedServer(
        args.server_processes,
        args.server_queue,
        (conninfo, args.mode, args.group_window, args.group_wait_ms, args.backlog_limit),
    )
    started = time.monotonic()
    started_wall = datetime.now(UTC)
    workers: list[WorkerProcess] = []
    if args.mode == "queue":
        extra: dict[str, list[str]] = {}
        if args.kill_worker_on_analysis:
            extra["w1"] = ["--kill-on-analysis", str(args.kill_worker_on_analysis)]
        if args.write_failure_rate:
            for number in range(1, args.workers + 1):
                extra.setdefault(f"w{number}", []).extend(
                    ["--write-failure-rate", str(args.write_failure_rate), "--fault-seed", str(args.seed)]
                )
        workers = start_workers(conninfo, args.workers, args, started, "w", extra)
    sender = Sender(server, sends, args)
    sampler = Sampler(conninfo, server, sender, sends)
    sampler.start(args.db_container or None)
    send_started = time.monotonic()
    sender.run(send_started + 0.2)
    send_ended = time.monotonic()
    monitor = psycopg.connect(conninfo, autocommit=True)
    drained = drain(monitor, server, args.mode, time.monotonic() + args.drain_seconds)
    drain_ended = time.monotonic()
    reprocess: dict[str, Any] | None = None
    if args.mode == "queue" and args.reprocess_dlq:
        before = collect(monitor, sends)
        stop_workers(workers)
        result = subprocess.run(
            [sys.executable, "-m", "incident_intelligence", "alerts", "reprocess-dlq"],
            env={**os.environ, "INTELLIGENCE_DATABASE_URL": conninfo},
            capture_output=True,
            text=True,
            check=True,
        )
        reprocess_started = time.monotonic()
        workers += start_workers(conninfo, 1, args, started, "r", {})
        drained_again = drain(monitor, server, args.mode, time.monotonic() + args.drain_seconds)
        reprocess = {
            "before": {key: before[key] for key in ("alerts", "jobs", "dead_letters")},
            "command_output": result.stdout.strip().splitlines(),
            "drained": drained_again,
            "drain_s": round(time.monotonic() - reprocess_started, 2),
        }
    sampler.stop()
    stop_workers(workers)
    server.shutdown()
    metrics = collect(monitor, sends)
    acked = [
        (send.acked - send.first_attempt) * 1000.0 for send in sends if send.acked and send.first_attempt
    ]
    lag = [(send.first_attempt - send.scheduled) * 1000.0 for send in sends if send.first_attempt]
    cpu = [value for _, value in sampler.cpu]
    tps = [row["commit_tps"] for row in sampler.series if row["commit_tps"] is not None]
    overall_tps = None
    if len(sampler.series) >= 2:
        first, last = sampler.series[0], sampler.series[-1]
        overall_tps = round((last["commits"] - first["commits"]) / max(0.001, last["t"] - first["t"]), 1)
    dispatch_s = (
        max(lag_point for lag_point in (send.first_attempt or 0 for send in sends)) - sends[0].scheduled
    )
    result_doc: dict[str, Any] = {
        "scenario": args.name,
        "schema": schema,
        "measured_at": started_wall.isoformat(),
        "config": {key: value for key, value in vars(args).items() if key not in ("out",)},
        "timing": {
            "send_s": round(send_ended - send_started, 2),
            "drain_s": round(drain_ended - send_ended, 2),
            "drained": drained,
            "dispatch_s": round(dispatch_s, 2),
            "dispatch_rate": round(len(sends) / max(0.001, dispatch_s), 1),
        },
        "sends": {
            "total": len(sends),
            "duplicates_planned": sum(1 for send in sends if send.duplicate),
            "attempts": sum(send.attempts for send in sends),
            "attempt_outcomes": dict(sender.attempt_outcomes),
            "final": dict(Counter(send.final for send in sends)),
            "late_completions": dict(sender.late_completions),
            "ack_ms": distribution(acked),
            "sender_lag_ms": distribution(lag),
        },
        **metrics,
        "backlog": {
            "unjudged_max": max((row["unjudged_alerts"] for row in sampler.series), default=0),
            "server_inflight_max": max((row["server_inflight"] for row in sampler.series), default=0),
            "series": sampler.series,
        },
        "db": {
            "cpu_percent": distribution(cpu),
            "cpu_series": sampler.cpu,
            "commit_tps": distribution(tps),
            "commit_tps_overall": overall_tps,
            "lock_waits_max": max((row["lock_waits"] for row in sampler.series), default=0),
            "probe_ms": distribution(sampler.probe_ms),
        },
        "workers": worker_report(workers),
        "consistency": {
            # Worker별 커밋된 분석 행 = 완료(DONE) 보고 수 → 실패·종료 시도의 잔존 행 0 (강제 종료 Worker는 보고 없음)
            "analysis_rows_by_worker": dict(
                monitor.execute(
                    "SELECT worker, count(*) FROM alert_analysis GROUP BY 1 ORDER BY 1"
                ).fetchall()
            ),
            "worker_done": {
                worker.owner: ((worker.summary() or {}).get("outcomes") or {}).get("DONE")
                for worker in workers
            },
        }
        if workers
        else None,
        "kill_recovery": kill_recovery(monitor, workers, started_wall, started)
        if args.kill_worker_on_analysis
        else None,
        "reprocess_dlq": reprocess,
    }
    monitor.close()
    return result_doc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--name", required=True, help="시나리오 이름 (스키마 p5_<이름>)")
    parser.add_argument("--mode", choices=["sync", "queue"], required=True)
    parser.add_argument("--rate", type=float, required=True, help="전송 건/s")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-schema", default="public")
    parser.add_argument("--alerts", type=int, default=2000, help="고유 알림 목표 수 (실행 단위 선택, 이상)")
    parser.add_argument("--duplicate-ratio", type=float, default=0.3)
    parser.add_argument("--duplicate-spread", type=int, default=200, help="중복 재전송 위치 상한(칸)")
    parser.add_argument("--shuffle-window", type=float, default=50, help="순서 뒤섞임 칸 수")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--server-processes", type=int, default=8)
    parser.add_argument("--server-queue", type=int, default=64)
    parser.add_argument("--client-timeout", type=float, default=2.0)
    parser.add_argument("--max-send-attempts", type=int, default=6)
    parser.add_argument("--retry-base", type=float, default=0.1, help="발신 재시도 기본 지연 초")
    parser.add_argument("--retry-cap", type=float, default=2.0)
    parser.add_argument("--group-window", type=float, default=300.0, help="그룹 시간 창 초")
    parser.add_argument("--group-wait-ms", type=float, default=500.0, help="E2 그룹 첫 분석 대기")
    parser.add_argument("--backlog-limit", type=int, default=2000, help="E2 적체 상한(0 = 없음)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--lease-seconds", type=float, default=5.0)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--poll-interval", type=float, default=0.05)
    parser.add_argument("--kill-worker-on-analysis", type=int, help="w1을 N번째 분석 커밋 직전 강제 종료")
    parser.add_argument("--write-failure-rate", type=float, default=0.0)
    parser.add_argument(
        "--reprocess-dlq", action="store_true", help="배수 후 reprocess-dlq + 정상 Worker 1개로 재배수"
    )
    parser.add_argument("--drain-seconds", type=float, default=60.0)
    parser.add_argument("--db-container", default=DB_CONTAINER, help="docker stats 대상 ('' = 미측정)")
    parser.add_argument(
        "--replace", action="store_true", help="같은 이름 스키마 삭제 후 재생성 (p5_ 접두사 한정)"
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = run(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8"
    )
    summary = {
        "scenario": result["scenario"],
        "lost": result["alerts"]["lost"],
        "duplicate_analyses": result["analyses"]["duplicate"],
        "full": result["analyses"]["full"],
        "groups": result["analyses"]["groups"],
        "latency_p50": result["latency_ms"]["p50"],
        "latency_p95": result["latency_ms"]["p95"],
        "final": result["sends"]["final"],
        "backlog_max": result["backlog"]["unjudged_max"],
        "db_cpu_max": result["db"]["cpu_percent"]["max"],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
