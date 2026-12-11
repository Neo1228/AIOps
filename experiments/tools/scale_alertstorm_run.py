#!/usr/bin/env python3
"""알림 폭증 대규모 재생 측정 (EXP-0113).

실제 데이터(Azure Functions 2021 도착 시각, Alibaba v2022 호출 그래프)에서 만든 알림 흐름을
Incident Intelligence 수신 경로(`QueuedIngest` → `PostgresAlertRepository.enqueue`)와
수신 버퍼 후보(Redis Streams, Redpanda)에 같은 방식으로 흘려 측정한다. 일회용 컨테이너만 사용하며
공유 스택(`aiops-*`)은 건드리지 않는다. 종료 시 컨테이너·임시 DB 제거.

선행: `scale_alertstorm_dataset.py` 실행(파생 `arrivals.npz`·`topology.npz`).

    uv run --project intelligence --with numpy --with redis --with confluent-kafka \
        python experiments/tools/scale_alertstorm_run.py run --mode pg1 --scenario ladder --rate 1000 \
        --duration 60 --out docs/evidence/2026-12-12/alert-storm/pg1-r1000.json

모드: pg1 = 알림 1건당 트랜잭션(현행 `Watch._emit` 형태), pgb = 마이크로배치 트랜잭션,
redis = Streams 버퍼 + 배치 소비자 → PG, kafka = Redpanda 버퍼 + 배치 소비자 → PG.
시나리오: ladder(Azure 연속 구간을 평균 속도에 맞춰 시간 축소), spike(기본 → 10배 → 기본),
diurnal(Azure 하루를 --duration 초로 압축).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid5

import numpy as np
import psycopg
from incident_intelligence.alert_processing.adapters.postgres_alert_repository import PostgresAlertRepository
from incident_intelligence.alert_processing.application.ingest_alerts import QueuedIngest
from incident_intelligence.alert_processing.domain.alert import Alert, IngestOutcome, group_key
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event
from incident_intelligence.persistence.schema_migrator import migrate

DERIVED = Path.home() / ".local/state/aiops/datasets/alertstorm-derived"
PG_IMAGE = "pgvector/pgvector:pg17"
REDIS_IMAGE = "redis:7.4-alpine"
RP_IMAGE = "docker.redpanda.com/redpandadata/redpanda:v25.2.10"
PG_NAME, REDIS_NAME, RP_NAME = "nrv-alertstorm-pg", "nrv-alertstorm-redis", "nrv-alertstorm-rp"
PG_PORT, REDIS_PORT, RP_PORT = 55433, 56379, 59194
NAMESPACE = __import__("uuid").UUID("0b6f8d3e-3c1d-4f6e-9d57-6a1f1d2d9c01")
WINDOW = timedelta(minutes=5)
RUN_ID = "scale-storm"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TOPIC = "scale_alerts"
STREAM = "scale:alerts"
GROUP = "analysis"


def sh(*command: str, check: bool = True, timeout: int = 120) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if check and done.returncode != 0:
        raise RuntimeError(f"{command}: {done.stderr.strip()}")
    return done.stdout.strip()


# --- 데이터 → 알림 계획 ---


def _letters(number: int) -> str:
    """서비스 이름: 숫자 없는 식별자(a2 정규화가 숫자를 치환하므로 이름 충돌 방지). 예: ms-baq."""
    chars = ""
    value = number
    while True:
        chars = chr(97 + value % 26) + chars
        value //= 26
        if value == 0:
            return "ms-" + chars


def load_topology(seed: int, apps: int) -> tuple[list[str], list[list[tuple[int, float]]]]:
    topo = np.load(DERIVED / "topology.npz")
    names = topo["names"]
    um, dm, count = topo["um"], topo["dm"], topo["count"]
    callers: dict[int, list[tuple[int, float]]] = {}
    for caller, callee, weight in zip(um.tolist(), dm.tolist(), count.tolist(), strict=True):
        callers.setdefault(callee, []).append((caller, weight))
    rng = np.random.default_rng(seed)
    roots = [service for service, group in callers.items() if len(group) >= 3]
    chosen = rng.choice(roots, size=apps, replace=False)
    neighborhoods: list[list[tuple[int, float]]] = []
    for root in chosen.tolist():
        near = sorted(callers[root], key=lambda item: -item[1])[:12]
        neighborhoods.append([(root, float(sum(w for _, w in near)) * 0.6), *near])
    return [_letters(number) for number in range(len(names))], neighborhoods


def plan_arrivals(scenario: str, rate: float, duration: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(전송 시각 s, app 색인, func 색인). 시간 축은 Azure 실제 도착 간격 비율을 보존해 압축."""
    arrivals = np.load(DERIVED / "arrivals.npz")
    t, app, func = arrivals["t"], arrivals["app"], arrivals["func"]
    if scenario == "ladder":
        total = int(rate * duration)
        start = int(np.searchsorted(t, 305 * 3600.0))  # 가장 붐비는 시간 부근에서 시작
        start = min(start, len(t) - total - 1)
        parts = [(start, total, duration)]
    elif scenario == "spike":
        first, burst, last = int(rate * 60), int(rate * 10 * 20), int(rate * 40)
        start = int(np.searchsorted(t, 305 * 3600.0))
        parts = [(start, first, 60.0), (start + first, burst, 20.0), (start + first + burst, last, 40.0)]
    elif scenario == "diurnal":
        low = int(np.searchsorted(t, 86400.0 * 3))
        high = int(np.searchsorted(t, 86400.0 * 4))
        parts = [(low, high - low, duration)]
    else:
        raise ValueError(scenario)
    times, apps, funcs, offset = [], [], [], 0.0
    for start, count, span in parts:
        seg = t[start : start + count]
        times.append(offset + (seg - seg[0]) * (span / max(seg[-1] - seg[0], 1e-9)))
        apps.append(app[start : start + count])
        funcs.append(func[start : start + count])
        offset += span
    return np.concatenate(times), np.concatenate(apps), np.concatenate(funcs)


def build_items(
    scenario: str, rate: float, duration: float, seed: int, duplicate_ratio: float
) -> dict[str, Any]:
    send, apps, funcs = plan_arrivals(scenario, rate, duration)
    names, neighborhoods = load_topology(seed, int(apps.max()) + 1)
    rng = np.random.default_rng(seed + 1)
    count = len(send)
    service = np.empty(count, dtype=np.int32)
    for app_index in np.unique(apps):
        hood = neighborhoods[int(app_index)]
        weights = np.array([w for _, w in hood], dtype=np.float64)
        picks = np.flatnonzero(apps == app_index)
        service[picks] = rng.choice([s for s, _ in hood], size=len(picks), p=weights / weights.sum())
    code = (funcs % 2).astype(np.int8)  # 0 latency, 1 error (원본 함수 색인 홀짝)
    dup_pick = rng.random(count) < duplicate_ratio
    dup_at = send[dup_pick] + rng.uniform(0.05, 2.0, size=int(dup_pick.sum()))
    order_main = np.arange(count)
    all_t = np.concatenate([send, dup_at])
    all_idx = np.concatenate([order_main, order_main[dup_pick]])
    all_dup = np.concatenate([np.zeros(count, bool), np.ones(int(dup_pick.sum()), bool)])
    order = np.argsort(all_t, kind="stable")
    return {
        "names": names,
        "t": all_t[order],
        "idx": all_idx[order],
        "dup": all_dup[order],
        "service": service,
        "app": apps.astype(np.int32),
        "code": code,
        "unique": count,
    }


def make_alert(plan: dict[str, Any], index: int, observed: float, sent: float) -> Alert:
    svc = plan["names"][plan["service"][index]]
    kind = "error" if plan["code"][index] else "latency"
    key = f"{RUN_ID}/{index}"
    event = Event(
        event_id=uuid5(NAMESPACE, key),
        run_id=RUN_ID,
        source=f"watch/{key}",
        observed_at=datetime.fromtimestamp(observed, UTC),
        service=svc,
        message=f"{kind} anomaly on {svc}",
        level="WARN",
        logger="monitoring.watch",
        error_code=f"ANOMALY_{kind.upper()}",
        category=ErrorCategory.SYSTEM_FAILURE,
    )
    return Alert(key, event, datetime.fromtimestamp(sent, UTC))


# --- 수신: PG ---

EVENT_COLS = (
    "event_id, run_id, source, observed_at, service, logger, level, error_code, category, message, "
    "trace_id, exception_class, http_status"
)


def event_row(alert: Alert) -> tuple[Any, ...]:
    e = alert.event
    return (e.event_id, e.run_id, e.source, e.observed_at, e.service, e.logger, e.level, e.error_code,
            e.category.value if e.category else None, e.message, None, None, None)  # fmt: skip


def evidence_row(alert: Alert) -> tuple[Any, ...]:
    e = alert.event
    kind = "error" if (e.error_code or "").endswith("ERROR") else "latency"
    return (e.event_id, e.run_id, "METRIC", e.service, "anomaly", kind, e.service, datetime.now(UTC))


INSERT_EVIDENCE = (
    "INSERT INTO event_evidence (event_id, run_id, kind, candidate_service, candidate_operation, "
    "candidate_error_type, metric_signals, processing_ms, collected_at) VALUES (%s, %s, %s, %s, %s, %s, "
    "jsonb_build_array(jsonb_build_object('kind','anomaly','service',%s::text,'location','prom','series','s','value',1.0)), 0, %s) "
    "ON CONFLICT DO NOTHING"
)
INSERT_EVENT = f"INSERT INTO event ({EVENT_COLS}) VALUES ({', '.join(['%s'] * 13)}) ON CONFLICT DO NOTHING"


def ingest_single(connection: psycopg.Connection, ingest: QueuedIngest, alert: Alert) -> str:
    """현행 `Watch._emit`과 같은 한 트랜잭션: Event 저장 + 근거 + 큐 등록."""
    with connection.transaction():
        connection.execute(INSERT_EVENT, event_row(alert))
        connection.execute(INSERT_EVIDENCE, evidence_row(alert))
        return ingest.ingest(alert).value


BATCH_SQL = """
WITH ev AS (
    INSERT INTO event (event_id, run_id, source, observed_at, service, logger, level, error_code, category, message)
    SELECT * FROM unnest(%(eid)s::uuid[], %(run)s::text[], %(src)s::text[], %(obs)s::timestamptz[],
        %(svc)s::text[], %(lg)s::text[], %(lv)s::text[], %(code)s::text[], %(cat)s::text[], %(msg)s::text[])
    ON CONFLICT DO NOTHING RETURNING 1
), evd AS (
    INSERT INTO event_evidence (event_id, run_id, kind, candidate_service, candidate_operation,
        candidate_error_type, metric_signals, processing_ms, collected_at)
    SELECT eid, run, 'METRIC', svc, 'anomaly', et,
        jsonb_build_array(jsonb_build_object('kind','anomaly','service',svc,'location','prom','series','s','value',1.0)),
        0, now()
    FROM unnest(%(eid)s::uuid[], %(run)s::text[], %(svc)s::text[], %(et)s::text[]) AS t(eid, run, svc, et)
    ON CONFLICT DO NOTHING RETURNING 1
), al AS (
    INSERT INTO alert (alert_key, group_key, event_id, fingerprint, occurred_at, first_sent_at, received_at)
    SELECT * FROM unnest(%(key)s::text[], %(gk)s::text[], %(eid)s::uuid[], %(fp)s::text[], %(obs)s::timestamptz[],
        %(sent)s::timestamptz[], %(recv)s::timestamptz[])
    ON CONFLICT (alert_key) DO NOTHING RETURNING group_key
), cnt AS (
    SELECT group_key, count(*)::int AS n FROM al GROUP BY group_key
)
INSERT INTO alert_group_job (group_key, status, alert_count, available_at, created_at, updated_at)
SELECT group_key, 'PENDING', n, now() + interval '500 milliseconds', now(), now() FROM cnt ORDER BY group_key
ON CONFLICT (group_key) DO UPDATE SET
    alert_count = alert_group_job.alert_count + EXCLUDED.alert_count,
    status = CASE WHEN alert_group_job.status = 'DONE' THEN 'PENDING' ELSE alert_group_job.status END,
    available_at = CASE WHEN alert_group_job.status = 'DONE' THEN EXCLUDED.available_at
                        ELSE alert_group_job.available_at END,
    updated_at = EXCLUDED.updated_at
"""


def ingest_batch(connection: psycopg.Connection, alerts: list[Alert]) -> int:
    """마이크로배치 수신(제안 변형, 현행 코드 아님). 같은 테이블·제약·그룹 키 규칙."""
    now = datetime.now(UTC)
    params = {
        "eid": [a.event.event_id for a in alerts],
        "run": [a.event.run_id for a in alerts],
        "src": [a.event.source for a in alerts],
        "obs": [a.event.observed_at for a in alerts],
        "svc": [a.event.service for a in alerts],
        "lg": [a.event.logger for a in alerts],
        "lv": [a.event.level for a in alerts],
        "code": [a.event.error_code for a in alerts],
        "cat": ["SYSTEM_FAILURE"] * len(alerts),
        "msg": [a.event.message for a in alerts],
        "et": ["error" if (a.event.error_code or "").endswith("ERROR") else "latency" for a in alerts],
        "key": [a.alert_key for a in alerts],
        "gk": [group_key(a, WINDOW) for a in alerts],
        "fp": [a.fingerprint for a in alerts],
        "sent": [a.first_sent_at for a in alerts],
        "recv": [now] * len(alerts),
    }
    with connection.transaction():
        connection.execute(BATCH_SQL, params)
    return len(alerts)


# --- 수신 프로세스 ---


def sleep_until(target: float) -> None:
    while True:
        remaining = target - time.time()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.002) if remaining > 0.004 else 0)


def intake_main(
    shard: int,
    plan: dict[str, Any],
    mode: str,
    conninfo: str,
    start_at: float,
    deadline: float,
    counters: Any,
    result_queue: Any,
    batch: int,
) -> None:
    mine = np.flatnonzero(np.arange(len(plan["t"])) % plan["procs"] == shard)
    t_all, idx_all, _dup_all = plan["t"][mine], plan["idx"][mine], plan["dup"][mine]
    lat: list[float] = []
    service_ms: list[float] = []
    late: list[float] = []
    stamps: list[float] = []
    outcomes: Counter[str] = Counter()
    observed: dict[int, float] = {}
    connection = None
    ingest = None
    producer = redis_client = None
    if mode in ("pg1", "pgb"):
        connection = psycopg.connect(conninfo, autocommit=True)
        ingest = QueuedIngest(PostgresAlertRepository(connection), backlog_limit=None)
    elif mode == "redis":
        import redis

        redis_client = redis.Redis(port=REDIS_PORT, decode_responses=False)
    else:
        from confluent_kafka import Producer

        producer = Producer(
            {"bootstrap.servers": f"127.0.0.1:{RP_PORT}", "acks": "all", "linger.ms": 5,
             "queue.buffering.max.messages": 500000, "compression.type": "none"}
        )  # fmt: skip
    pending_cb = [0]

    def delivered(scheduled: float, called: float) -> Any:
        def callback(error: Any, _msg: Any) -> None:
            pending_cb[0] -= 1
            now = time.time()
            if error is None:
                lat.append(now - scheduled)
                service_ms.append((now - called) * 1000)
                stamps.append(now)
                with counters["accepted"].get_lock():
                    counters["accepted"].value += 1
            else:
                outcomes["PRODUCE_ERROR"] += 1

        return callback

    position = 0
    total = len(t_all)
    while position < total:
        scheduled = start_at + float(t_all[position])
        sleep_until(scheduled)
        now = time.time()
        if now > deadline:
            outcomes["NOT_SUBMITTED"] += total - position
            break
        group = [position]
        if mode == "pgb":
            while (
                len(group) < batch
                and position + len(group) < total
                and start_at + float(t_all[position + len(group)]) <= now
            ):
                group.append(position + len(group))
        position += len(group)
        called = time.time()
        alerts = []
        for member in group:
            index = int(idx_all[member])
            observed.setdefault(index, called)
            alerts.append(make_alert(plan, index, observed[index], called))
        try:
            if mode == "pg1":
                assert connection is not None and ingest is not None
                outcome = ingest_single(connection, ingest, alerts[0])
                outcomes[outcome] += 1
                done = time.time()
                lat.append(done - scheduled)
                service_ms.append((done - called) * 1000)
                stamps.append(done)
                late.append(called - scheduled)
                if outcome == IngestOutcome.ACCEPTED.value:
                    with counters["accepted"].get_lock():
                        counters["accepted"].value += 1
            elif mode == "pgb":
                assert connection is not None
                ingest_batch(connection, alerts)
                done = time.time()
                for member in group:
                    lat.append(done - (start_at + float(t_all[member])))
                    stamps.append(done)
                service_ms.append((done - called) * 1000)
                late.append(called - scheduled)
                outcomes["BATCHED"] += len(group)
                with counters["accepted"].get_lock():
                    counters["accepted"].value += len(group)
            elif mode == "redis":
                a = alerts[0]
                redis_client.xadd(  # type: ignore[union-attr]
                    STREAM,
                    {
                        "k": a.alert_key,
                        "i": int(idx_all[group[0]]),
                        "o": observed[int(idx_all[group[0]])],
                        "s": called,
                    },  # fmt: skip
                )
                done = time.time()
                lat.append(done - scheduled)
                service_ms.append((done - called) * 1000)
                stamps.append(done)
                late.append(called - scheduled)
                outcomes["XADD"] += 1
                with counters["accepted"].get_lock():
                    counters["accepted"].value += 1
            else:
                a = alerts[0]
                payload = json.dumps(
                    {"i": int(idx_all[group[0]]), "o": observed[int(idx_all[group[0]])], "s": called}
                )
                pending_cb[0] += 1
                while True:
                    try:
                        producer.produce(  # type: ignore[union-attr]
                            TOPIC, payload.encode(), key=a.event.service.encode(),
                            on_delivery=delivered(scheduled, called),
                        )  # fmt: skip
                        break
                    except BufferError:
                        producer.poll(0.05)  # type: ignore[union-attr]
                producer.poll(0)  # type: ignore[union-attr]
                late.append(called - scheduled)
                outcomes["PRODUCED"] += 1
        except Exception as error:  # 수신 측 실패는 유실로 센다
            outcomes[f"ERROR:{type(error).__name__}"] += len(group)
    if producer is not None:
        producer.flush(60)
    unique_idx = sorted(observed)
    result_queue.put(
        {
            "shard": shard,
            "lat": np.array(lat, dtype=np.float32),
            "service_ms": np.array(service_ms, dtype=np.float32),
            "late": np.array(late, dtype=np.float32),
            "stamps": np.array(stamps, dtype=np.float64),
            "outcomes": dict(outcomes),
            "observed_idx": np.array(unique_idx, dtype=np.int64),
            "observed_t": np.array([observed[i] for i in unique_idx], dtype=np.float64),
            "last": time.time(),
        }
    )


# --- 소비자 (브로커 → PG 배치) ---


def consumer_main(kind: str, name: str, conninfo: str, plan: dict[str, Any], counters: Any, stop: Any,
                  max_batch: int) -> None:  # fmt: skip
    connection = psycopg.connect(conninfo, autocommit=True)
    consumed = 0

    def to_alerts(rows: list[tuple[int, float, float]]) -> list[Alert]:
        return [make_alert(plan, i, o, s) for i, o, s in rows]

    if kind == "redis":
        import redis

        client = redis.Redis(port=REDIS_PORT, decode_responses=False)
        try:
            client.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except redis.ResponseError:
            pass
        while not stop.is_set():
            # 수명 만료로 남은 항목(다른 소비자의 미확인)을 먼저 인수
            claimed = client.xautoclaim(
                STREAM, GROUP, name, min_idle_time=3000, start_id="0-0", count=max_batch
            )
            entries = claimed[1] if claimed and claimed[1] else []
            if not entries:
                got = client.xreadgroup(GROUP, name, {STREAM: ">"}, count=max_batch, block=200)
                entries = got[0][1] if got else []
            if not entries:
                continue
            rows = [(int(f[b"i"]), float(f[b"o"]), float(f[b"s"])) for _, f in entries]
            ingest_batch(connection, to_alerts(rows))
            client.xack(STREAM, GROUP, *[eid for eid, _ in entries])
            with counters["consumed"].get_lock():
                counters["consumed"].value += len(entries)
            consumed += len(entries)
    else:
        from confluent_kafka import Consumer, KafkaError

        consumer = Consumer(
            {"bootstrap.servers": f"127.0.0.1:{RP_PORT}", "group.id": GROUP, "enable.auto.commit": False,
             "auto.offset.reset": "earliest", "session.timeout.ms": 6000, "heartbeat.interval.ms": 1000,
             "partition.assignment.strategy": "cooperative-sticky"}
        )  # fmt: skip
        consumer.subscribe([TOPIC])
        while not stop.is_set():
            messages = consumer.consume(num_messages=max_batch, timeout=0.3)
            good = [m for m in messages if m.error() is None]
            if not good:
                continue
            rows = []
            for message in good:
                body = json.loads(message.value())
                rows.append((body["i"], body["o"], body["s"]))
            ingest_batch(connection, to_alerts(rows))
            consumer.commit(asynchronous=False)
            with counters["consumed"].get_lock():
                counters["consumed"].value += len(good)
            consumed += len(good)
        consumer.close()
    _ = KafkaError if False else None  # noqa: F841


# --- 워커 ---


class Worker:
    def __init__(self, owner: str, conninfo: str, lease: float) -> None:
        env = {**os.environ, "INTELLIGENCE_DATABASE_URL": conninfo, "PYTHONUNBUFFERED": "1"}
        self.owner = owner
        self.process = subprocess.Popen(
            [sys.executable, "-m", "incident_intelligence", "alerts", "work", "--owner", owner,
             "--lease-seconds", str(lease), "--poll-interval", "0.05"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        self.lines: list[str] = []
        self.ready = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()
        if not self.ready.wait(60):
            raise RuntimeError(f"worker {owner} 기동 실패")

    def _read(self) -> None:
        assert self.process.stdout
        for line in self.process.stdout:
            self.lines.append(line.rstrip())
            if line.startswith("ready"):
                self.ready.set()

    def summary(self) -> dict[str, Any] | None:
        for line in reversed(self.lines):
            if line.startswith("{"):
                return json.loads(line)
        return None


# --- 관측 ---


class Sampler:
    def __init__(self, conninfo: str, containers: list[str], mode: str) -> None:
        self.connection = psycopg.connect(conninfo, autocommit=True)
        self.series: list[dict[str, Any]] = []
        self.resources: dict[str, list[tuple[float, float, float]]] = {name: [] for name in containers}
        self.mode = mode
        self.stop = threading.Event()
        self.t0 = time.time()
        self.names = containers
        self.docker = subprocess.Popen(
            ["docker", "stats", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}", *containers],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )  # fmt: skip
        self.threads = [threading.Thread(target=self._docker, daemon=True),
                        threading.Thread(target=self._db, daemon=True)]  # fmt: skip
        self.extra: Any = None

    def start(self) -> None:
        for thread in self.threads:
            thread.start()

    def close(self) -> None:
        self.stop.set()
        self.docker.terminate()
        self.docker.wait()
        for thread in self.threads:
            thread.join(timeout=5)
        self.connection.close()

    def _docker(self) -> None:
        assert self.docker.stdout
        for line in self.docker.stdout:
            for part in ANSI.sub("\n", line).splitlines():
                bits = part.strip().split("|")
                if len(bits) == 3 and bits[0] in self.resources:
                    cpu = float(bits[1].rstrip("%") or 0)
                    used = bits[2].split("/")[0].strip()
                    value = float(re.match(r"[\d.]+", used).group())  # type: ignore[union-attr]
                    unit = used[len(re.match(r"[\d.]+", used).group()) :]  # type: ignore[union-attr]
                    mib = value * {"GiB": 1024, "MiB": 1, "KiB": 1 / 1024, "B": 1 / 1048576}.get(unit, 1)
                    self.resources[bits[0]].append((round(time.time() - self.t0, 1), cpu, round(mib, 1)))

    def _db(self) -> None:
        last_commits: tuple[float, int] | None = None
        while not self.stop.wait(1.0):
            try:
                c = self.connection
                jobs = dict(c.execute("SELECT status, count(*) FROM alert_group_job GROUP BY 1").fetchall())
                row = c.execute(
                    "SELECT coalesce(sum(alert_count - judged_count) FILTER (WHERE status IN ('PENDING','RUNNING')),0),"
                    " coalesce(sum(judged_count),0), coalesce(sum(alert_count),0) FROM alert_group_job"
                ).fetchone()
                locks = c.execute(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'"
                ).fetchone()[0]
                commits = c.execute(
                    "SELECT xact_commit FROM pg_stat_database WHERE datname=current_database()"
                ).fetchone()[0]
                dead = c.execute(
                    "SELECT relname, n_dead_tup FROM pg_stat_user_tables WHERE relname IN "
                    "('alert_group_job','alert','event')"
                ).fetchall()
                now = time.time()
                tps = None
                if last_commits:
                    tps = round((commits - last_commits[1]) / (now - last_commits[0]), 1)
                last_commits = (now, commits)
                self.series.append(
                    {
                        "t": round(now - self.t0, 1),
                        "jobs": jobs,
                        "backlog": int(row[0]),
                        "judged": int(row[1]),
                        "queued": int(row[2]),
                        "lock_waits": locks,
                        "tps": tps,
                        "dead": dict(dead),
                    }  # fmt: skip
                )
            except psycopg.Error:
                pass


# --- 컨테이너 ---


def start_pg() -> str:
    sh("docker", "rm", "-f", PG_NAME, check=False)
    sh("docker", "run", "-d", "--rm", "--name", PG_NAME, "-m", "1g", "--cpus", "4", "--shm-size", "256m",
       "-e", "POSTGRES_PASSWORD=scale", "-p", f"127.0.0.1:{PG_PORT}:5432", PG_IMAGE,
       "-c", "max_connections=200", "-c", "shared_buffers=256MB", "-c", "track_io_timing=on")  # fmt: skip
    url = f"postgresql://postgres:scale@127.0.0.1:{PG_PORT}"
    for _ in range(90):  # 초기화용 임시 서버 뒤 재시작을 건너뛰도록 실제 접속 확인
        try:
            psycopg.connect(url + "/postgres", connect_timeout=2).close()
            time.sleep(1.0)
            psycopg.connect(url + "/postgres", connect_timeout=2).close()
            break
        except psycopg.OperationalError:
            time.sleep(1)
    return url


def start_redis() -> None:
    sh("docker", "rm", "-f", REDIS_NAME, check=False)
    sh("docker", "run", "-d", "--rm", "--name", REDIS_NAME, "-m", "512m", "--cpus", "2",
       "-p", f"127.0.0.1:{REDIS_PORT}:6379", REDIS_IMAGE, "redis-server", "--appendonly", "yes")  # fmt: skip
    time.sleep(2)


def start_redpanda() -> None:
    sh("docker", "rm", "-f", RP_NAME, check=False)
    sh("docker", "run", "-d", "--rm", "--name", RP_NAME, "-m", "1g", "--cpus", "2",
       "-p", f"127.0.0.1:{RP_PORT}:{RP_PORT}", RP_IMAGE, "redpanda", "start", "--smp", "1",
       "--memory", "512M", "--reserve-memory", "0M", "--overprovisioned", "--node-id", "0", "--check=false",
       "--kafka-addr", f"PLAINTEXT://0.0.0.0:{RP_PORT}",
       "--advertise-kafka-addr", f"PLAINTEXT://127.0.0.1:{RP_PORT}")  # fmt: skip
    for _ in range(60):
        if "Healthy:" in sh("docker", "exec", RP_NAME, "rpk", "cluster", "health", check=False) and (
            "true" in sh("docker", "exec", RP_NAME, "rpk", "cluster", "health", check=False).lower()
        ):
            break
        time.sleep(1)
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": f"127.0.0.1:{RP_PORT}"})
    for future in admin.create_topics([NewTopic(TOPIC, num_partitions=4, replication_factor=1)]).values():
        future.result(30)


def stop_containers() -> None:
    sh("docker", "rm", "-f", PG_NAME, REDIS_NAME, RP_NAME, check=False, timeout=90)


# --- 실행 ---


def pct(values: np.ndarray, q: float) -> float | None:
    return round(float(np.quantile(values, q)) * 1000, 2) if len(values) else None


def calibrate(conninfo: str) -> dict[str, float]:
    """호스트 혼잡 보정값: 단일 연결 SELECT 1 왕복 p50, 최소 INSERT 트랜잭션 처리량."""
    with psycopg.connect(conninfo, autocommit=True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS _calib (i int)")
        rtts = []
        for _ in range(60):
            t = time.perf_counter()
            c.execute("SELECT 1").fetchone()
            rtts.append((time.perf_counter() - t) * 1000)
        t = time.perf_counter()
        for _ in range(60):
            with c.transaction():
                c.execute("INSERT INTO _calib VALUES (1)")
        tps = 60 / (time.perf_counter() - t)
        c.execute("DROP TABLE _calib")
    return {
        "select1_rtt_ms_p50": round(statistics.median(rtts), 2),
        "single_conn_insert_tx_per_s": round(tps, 1),
    }


def run(args: argparse.Namespace) -> dict[str, Any]:
    plan = build_items(args.scenario, args.rate, args.duration, args.seed, args.duplicate_ratio)
    plan["procs"] = args.intake_procs
    base = start_pg()
    dbname = f"scale_{int(time.time())}"
    with psycopg.connect(base + "/postgres", autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {dbname}")
    conninfo = f"{base}/{dbname}"
    with psycopg.connect(conninfo, autocommit=True) as c:
        migrate(c)
        c.execute("INSERT INTO observation_run (run_id, started_at) VALUES (%s, now())", (RUN_ID,))
        settings = {
            row[0]: row[1]
            for row in c.execute(
                "SELECT name, setting FROM pg_settings WHERE name IN ('max_connections','shared_buffers',"
                "'synchronous_commit','wal_level','max_wal_size','autovacuum','fsync')"
            ).fetchall()
        }
    calibration = calibrate(conninfo)
    containers = [PG_NAME]
    if args.mode == "redis":
        start_redis()
        containers.append(REDIS_NAME)
    if args.mode == "kafka":
        start_redpanda()
        containers.append(RP_NAME)
    ctx = mp.get_context("spawn")
    counters = {"accepted": ctx.Value("q", 0), "consumed": ctx.Value("q", 0)}
    stop = ctx.Event()
    result_queue = ctx.Queue()
    workers = [Worker(f"w{i}", conninfo, args.lease_seconds) for i in range(1, args.workers + 1)]
    consumers: list[Any] = []
    sampler = Sampler(conninfo, containers, args.mode)
    sampler.start()
    load_before = os.getloadavg()
    start_at = time.time() + 4.0
    deadline = start_at + args.duration * args.deadline_factor
    if args.mode in ("redis", "kafka"):
        for i in range(args.consumers):
            p = ctx.Process(
                target=consumer_main, args=(args.mode, f"c{i}", conninfo, plan, counters, stop, 500)
            )
            p.start()
            consumers.append(p)
    intakes = [
        ctx.Process(target=intake_main, args=(s, plan, args.mode, conninfo, start_at, deadline, counters,
                                              result_queue, args.batch))
        for s in range(args.intake_procs)
    ]  # fmt: skip
    events: list[dict[str, Any]] = []
    for p in intakes:
        p.start()

    def chaos() -> None:
        sleep_until(start_at + args.kill_at)
        if args.kill == "worker":
            victim = workers[0]
            victim.process.send_signal(signal.SIGKILL)
            events.append({"t": round(time.time() - start_at, 2), "event": f"SIGKILL {victim.owner}"})
            time.sleep(args.restart_after)
            workers[0] = Worker("w1r", conninfo, args.lease_seconds)
            events.append({"t": round(time.time() - start_at, 2), "event": "restart w1r"})
        elif args.kill == "consumer" and consumers:
            consumers[0].kill()
            events.append({"t": round(time.time() - start_at, 2), "event": "SIGKILL consumer c0"})
            time.sleep(args.restart_after)
            p = ctx.Process(
                target=consumer_main, args=(args.mode, "c0r", conninfo, plan, counters, stop, 500)
            )
            p.start()
            consumers.append(p)
            events.append({"t": round(time.time() - start_at, 2), "event": "restart consumer c0r"})

    if args.kill:
        threading.Thread(target=chaos, daemon=True).start()

    results = [result_queue.get(timeout=args.duration * args.deadline_factor + 180) for _ in intakes]
    for p in intakes:
        p.join(timeout=30)
    offer_end = max(r["last"] for r in results)
    accepted = counters["accepted"].value
    # 배수(drain): 소비·분석 완료 또는 제한 시간
    drain_started = time.time()
    drained_at = None
    while time.time() - drain_started < args.drain_limit:
        tail = sampler.series[-1] if sampler.series else None
        consumed_ok = args.mode in ("pg1", "pgb") or counters["consumed"].value >= accepted
        if (
            tail
            and consumed_ok
            and tail["backlog"] == 0
            and tail["queued"] > 0
            and not tail["jobs"].get("PENDING")
            and not tail["jobs"].get("RUNNING")
        ):  # noqa: E501
            drained_at = time.time()
            break
        time.sleep(1.0)
    stop.set()
    for p in consumers:
        p.join(timeout=20)
    for worker in workers:
        if worker.process.poll() is None:
            worker.process.send_signal(signal.SIGTERM)
    for worker in workers:
        try:
            worker.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            worker.process.kill()
    sampler.close()

    # --- 집계 ---
    lat = np.concatenate([r["lat"] for r in results])
    svc_ms = np.concatenate([r["service_ms"] for r in results])
    late = (
        np.concatenate([r["late"] for r in results]) if any(len(r["late"]) for r in results) else np.array([])
    )
    stamps = np.concatenate([r["stamps"] for r in results])
    outcomes: Counter[str] = Counter()
    for r in results:
        outcomes.update(r["outcomes"])
    obs_idx = np.concatenate([r["observed_idx"] for r in results])
    obs_t = np.concatenate([r["observed_t"] for r in results])
    # 기대 그룹 수 = 독립 산술(고유 (오류 코드, 서비스, 5분 창)); 기대 장애 수 = 고유 (app, 5분 창)
    expected_groups: set[tuple[Any, ...]] = set()
    expected_incidents: set[tuple[Any, ...]] = set()
    first_seen: dict[int, float] = {}
    for index, observed in zip(obs_idx.tolist(), obs_t.tolist(), strict=True):
        first_seen[index] = min(observed, first_seen.get(index, observed))
    obs_idx = np.array(sorted(first_seen), dtype=np.int64)
    for index, observed in first_seen.items():
        window = int(observed // WINDOW.total_seconds())
        expected_groups.add((int(plan["code"][index]), int(plan["service"][index]), window))
        expected_incidents.add((int(plan["app"][index]), window))
    thirds = np.array_split(np.sort(stamps), 3)
    drift = {}
    if len(lat) > 30:
        order = np.argsort(stamps)
        parts = np.array_split(lat[order], 3)
        drift = {
            f"third_{i + 1}": {"p95_ms": pct(part, 0.95), "p99_ms": pct(part, 0.99)}
            for i, part in enumerate(parts)
        }
    db: dict[str, Any] = {}
    with psycopg.connect(conninfo, autocommit=True) as c:
        one = lambda q: c.execute(q).fetchone()[0]  # noqa: E731
        stored = one("SELECT count(*) FROM alert")
        judged = one("SELECT count(*) FROM alert_judgment")
        distinct_judged = one("SELECT count(DISTINCT alert_key) FROM alert_judgment")
        groups = one("SELECT count(*) FROM alert_group_job")
        incidents = one("SELECT count(*) FROM alert_incident")
        full_dups = one(
            "SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) n FROM alert_analysis WHERE mode='QUEUE' "
            "AND kind='FULL' GROUP BY group_key) t"
        )
        analyses = one("SELECT count(*) FROM alert_analysis")
        e2e = c.execute(
            "SELECT percentile_cont(ARRAY[0.5,0.95,0.99]) WITHIN GROUP (ORDER BY extract(epoch FROM j.judged_at - a.first_sent_at)*1000) "
            "FROM alert_judgment j JOIN alert a USING (alert_key)"
        ).fetchone()[0]
        analysis_ms = c.execute(
            "SELECT percentile_cont(ARRAY[0.5,0.95,0.99]) WITHIN GROUP (ORDER BY processing_ms) FROM alert_analysis"
        ).fetchone()[0]
        sizes = dict(
            c.execute(
                "SELECT relname, pg_total_relation_size(oid) FROM pg_class WHERE relname IN "
                "('alert','event','event_evidence','alert_group_job','alert_judgment','alert_analysis')"
            ).fetchall()
        )
        stat = c.execute(
            "SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd, autovacuum_count, vacuum_count "
            "FROM pg_stat_user_tables WHERE relname IN ('alert_group_job','alert','event','alert_judgment')"
        ).fetchall()
        wal = c.execute("SELECT wal_bytes, wal_records FROM pg_stat_wal").fetchone()
        dbstat = c.execute(
            "SELECT xact_commit, xact_rollback, deadlocks, temp_files FROM pg_stat_database WHERE datname=current_database()"
        ).fetchone()
        t_vac = time.time()
        c.execute("VACUUM (ANALYZE) alert_group_job")
        vac_s = round(time.time() - t_vac, 3)
        after = c.execute(
            "SELECT n_dead_tup, pg_total_relation_size('alert_group_job') FROM pg_stat_user_tables WHERE relname='alert_group_job'"
        ).fetchone()
        errors = c.execute(
            "SELECT left(last_error, 200), count(*) FROM alert_dead_letter GROUP BY 1 ORDER BY 2 DESC LIMIT 5"
        ).fetchall()
        db = {
            "tables": [dict(zip(["rel", "live", "dead", "upd", "hot_upd", "autovac", "vac"], r, strict=True)) for r in stat],
            "sizes_bytes": sizes,
            "wal_bytes": int(wal[0]), "wal_records": int(wal[1]),
            "xact_commit": int(dbstat[0]), "xact_rollback": int(dbstat[1]), "deadlocks": int(dbstat[2]),
            "vacuum_alert_group_job_s": vac_s, "job_dead_after_vacuum": int(after[0]),
            "job_size_after_vacuum": int(after[1]), "dead_letter_errors": [list(e) for e in errors],
        }  # fmt: skip
    claim_ms: list[float] = []
    outcome_w: Counter[str] = Counter()
    for w in workers:
        s = w.summary()
        if s:
            claim_ms += s["claim_ms"]
            outcome_w.update(s["outcomes"])
    cpu = {n: [x[1] for x in v] for n, v in sampler.resources.items()}
    mem = {n: [x[2] for x in v] for n, v in sampler.resources.items()}
    window_s = max(offer_end - start_at, 1e-9)
    sent_unique = len(obs_idx)
    summary = {
        "mode": args.mode,
        "scenario": args.scenario,
        "offered_rate_mean": args.rate,
        "duration_s": args.duration,
        "unique_planned": plan["unique"],
        "sends_planned": len(plan["t"]),
        "load_average_before": [round(x, 1) for x in load_before],
        "calibration": calibration,
        "pg_settings": settings,
        "intake": {
            "accepted": int(accepted),
            "offer_window_s": round(window_s, 2),
            "accepted_rate_per_s": round(accepted / window_s, 1),
            "accepted_over_offered_ratio": round(accepted / len(plan["t"]), 4),
            "e2e_ms": {
                "p50": pct(lat, 0.5),
                "p95": pct(lat, 0.95),
                "p99": pct(lat, 0.99),
                "max": pct(lat, 1.0),
            },
            "service_ms": {
                "p50": round(float(np.quantile(svc_ms, 0.5)), 2) if len(svc_ms) else None,
                "p95": round(float(np.quantile(svc_ms, 0.95)), 2) if len(svc_ms) else None,
            },  # fmt: skip
            "lateness_ms": {"p95": pct(late, 0.95), "max": pct(late, 1.0)} if len(late) else None,
            "outcomes": dict(outcomes),
            "p99_drift": drift,
        },
        "drain": {
            "drained": drained_at is not None,
            "drain_s_after_offer_end": round(drained_at - offer_end, 2) if drained_at else None,
            "drain_limit_s": args.drain_limit,
            "consumed": int(counters["consumed"].value),
        },  # fmt: skip
        "correctness": {
            "unique_alerts_submitted": sent_unique,
            "alerts_stored": stored,
            "judged": judged,
            "lost_vs_stored": stored - distinct_judged,
            "lost_vs_submitted": sent_unique - distinct_judged,
            "duplicate_judgments": judged - distinct_judged,
            "groups": groups,
            "expected_groups": len(expected_groups),
            "groups_match": groups == len(expected_groups),
            "ground_truth_incidents(app,window)": len(expected_incidents),
            "alert_incidents": incidents,
            "alerts_per_group": round(stored / groups, 1) if groups else None,
            "duplicate_full_analyses": int(full_dups),
            "analyses_total": analyses,
        },
        "e2e_judged_ms_p50_p95_p99": [round(float(x), 1) for x in e2e]
        if e2e and e2e[0] is not None
        else None,
        "analysis_ms_p50_p95_p99": [round(float(x), 2) for x in analysis_ms]
        if analysis_ms and analysis_ms[0] is not None
        else None,
        "worker": {
            "outcomes": dict(outcome_w),
            "claim_ms_p95": round(float(np.quantile(claim_ms, 0.95)), 2) if claim_ms else None,
            "claims": len(claim_ms),
        },  # fmt: skip
        "queue": {
            "backlog_max": max((s["backlog"] for s in sampler.series), default=0),
            "lock_waits_max": max((s["lock_waits"] for s in sampler.series), default=0),
            "tps_max": max((s["tps"] or 0 for s in sampler.series), default=0),
        },  # fmt: skip
        "resources": {
            n: {
                "cpu_mean_pct": round(statistics.fmean(v), 1) if v else None,
                "cpu_max_pct": max(v) if v else None,
                "mem_max_mib": max(mem[n]) if mem[n] else None,
            }
            for n, v in cpu.items()
        },  # fmt: skip
        "db": db,
        "events": events,
        "worker_tail": {
            w.owner: [line[:300] for line in w.lines if not line.startswith("{")][-3:] for w in workers
        },
        "series_compact": [
            {k: s[k] for k in ("t", "backlog", "judged", "queued", "lock_waits", "tps")}
            for s in sampler.series[:: max(1, len(sampler.series) // 120)]
        ],  # fmt: skip
        "thirds_unused": len(thirds),
    }
    summary.pop("thirds_unused")
    if args.mode == "redis":
        c = __import__("redis").Redis(port=REDIS_PORT)
        summary["broker"] = {"xlen": c.xlen(STREAM), "used_memory": c.info("memory")["used_memory"]}
    if args.mode == "kafka":
        summary["broker"] = {
            "disk_bytes": sh("docker", "exec", RP_NAME, "du", "-sb", "/var/lib/redpanda/data", check=False)
        }
    with psycopg.connect(base + "/postgres", autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {dbname} WITH (FORCE)")
    stop_containers()
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["pg1", "pgb", "redis", "kafka"], required=True)
    r.add_argument("--scenario", choices=["ladder", "spike", "diurnal"], default="ladder")
    r.add_argument("--rate", type=float, default=200.0)
    r.add_argument("--duration", type=float, default=60.0)
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--duplicate-ratio", type=float, default=0.1)
    r.add_argument("--intake-procs", type=int, default=8)
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--consumers", type=int, default=2)
    r.add_argument("--batch", type=int, default=100)
    r.add_argument("--lease-seconds", type=float, default=5.0)
    r.add_argument("--deadline-factor", type=float, default=2.0)
    r.add_argument("--drain-limit", type=float, default=180.0)
    r.add_argument("--kill", choices=["worker", "consumer"], default=None)
    r.add_argument("--kill-at", type=float, default=20.0)
    r.add_argument("--restart-after", type=float, default=5.0)
    r.add_argument("--out", type=Path, required=True)
    sub.add_parser("cleanup")
    args = parser.parse_args()
    if args.command == "cleanup":
        stop_containers()
        return 0
    try:
        summary = run(args)
    finally:
        stop_containers()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=1, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: summary[k] for k in ("mode", "scenario", "intake", "drain", "correctness")},
            indent=1,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
