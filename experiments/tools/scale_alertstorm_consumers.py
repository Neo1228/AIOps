#!/usr/bin/env python3
"""독립 소비자·재생·재분배 측정 (EXP-0113 도입 서류 시나리오).

같은 N건(기본 1,000,000, 약 150 B JSON)을 PostgreSQL 보존 테이블(소비자별 커서),
Redis Streams(소비자 그룹), Redpanda(소비자 그룹)에 넣고 다음을 같은 방식으로 잰다.

  A 적재: 최대 속도 적재 시간·점유 메모리·디스크
  B 독립 소비자 1개 vs 3개 동시(분석·색인·평가가 각자 전부 읽음): 완료 시간
  C 재생: 새 알고리즘이 처음부터 전부 읽는 시간
  D 재분배: 소비자 2개 처리 중 3번째 합류·1개 강제 종료 시 중복 처리·누락·정지 시간

일회용 컨테이너 `nrv-consumers-*`만 사용하고 종료 시 제거한다.

    uv run --project intelligence --with redis --with confluent-kafka python \
        experiments/tools/scale_alertstorm_consumers.py run --events 1000000 --backend pg \
        --out docs/evidence/2026-12-12/alert-storm/consumers-pg.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psycopg

PG, RD, RP = "nrv-consumers-pg", "nrv-consumers-redis", "nrv-consumers-rp"
PORTS = {"pg": 55443, "redis": 56389, "kafka": 59204}
TOPIC, STREAM = "cons_events", "cons:events"
NORMALIZE = re.compile(r"\d+")


def sh(*cmd: str, check: bool = True) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if check and done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout.strip()


def payload(i: int) -> bytes:
    service = f"ms-{i % 97}"
    code = "ERR" if i % 3 else "LAT"
    return json.dumps(
        {
            "i": i,
            "svc": service,
            "code": code,
            "ts": 1700000000 + i // 200,
            "m": f"{code} anomaly on {service}",
        }
    ).encode()


# --- 알고리즘(소비 측 작업): 분석=그룹 키 집계, 색인=서비스 빈도, 평가=체크섬, 신규=(코드, 서비스) 집계 ---


class Algorithm:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.table: dict[str, int] = {}
        self.digest = hashlib.sha1()
        self.n = 0

    def feed(self, raw: bytes) -> None:
        self.n += 1
        body = json.loads(raw)
        if self.kind == "analysis":
            key = body["code"] + "|" + NORMALIZE.sub("<n>", body["m"]) + "@" + str(body["ts"] // 300)
        elif self.kind == "indexing":
            key = body["svc"]
        elif self.kind == "new-algorithm":
            key = body["code"] + body["svc"]
        else:
            self.digest.update(raw)
            return
        self.table[key] = self.table.get(key, 0) + 1


# --- 컨테이너 ---


def start(backend: str) -> None:
    port = PORTS[backend]
    if backend == "pg":
        sh("docker", "rm", "-f", PG, check=False)
        sh("docker", "run", "-d", "--rm", "--name", PG, "-m", "1g", "--cpus", "4", "-e", "POSTGRES_PASSWORD=x",
           "-p", f"127.0.0.1:{port}:5432", "pgvector/pgvector:pg17", "-c", "shared_buffers=256MB")  # fmt: skip
        for _ in range(60):
            if "accepting" in sh("docker", "exec", PG, "pg_isready", "-U", "postgres", check=False):
                time.sleep(1)
                return
            time.sleep(1)
    elif backend == "redis":
        sh("docker", "rm", "-f", RD, check=False)
        sh("docker", "run", "-d", "--rm", "--name", RD, "-m", "1g", "--cpus", "2", "-p", f"127.0.0.1:{port}:6379",
           "redis:7.4-alpine", "redis-server", "--appendonly", "yes")  # fmt: skip
        time.sleep(2)
    else:
        sh("docker", "rm", "-f", RP, check=False)
        sh("docker", "run", "-d", "--rm", "--name", RP, "-m", "1g", "--cpus", "2", "-p", f"127.0.0.1:{port}:{port}",
           "docker.redpanda.com/redpandadata/redpanda:v25.2.10", "redpanda", "start", "--smp", "1", "--memory", "512M",
           "--reserve-memory", "0M", "--overprovisioned", "--node-id", "0", "--check=false",
           "--kafka-addr", f"PLAINTEXT://0.0.0.0:{port}", "--advertise-kafka-addr", f"PLAINTEXT://127.0.0.1:{port}")  # fmt: skip
        for _ in range(60):
            if "true" in sh("docker", "exec", RP, "rpk", "cluster", "health", check=False).lower():
                break
            time.sleep(1)
        from confluent_kafka.admin import AdminClient, NewTopic

        admin = AdminClient({"bootstrap.servers": f"127.0.0.1:{port}"})
        for future in admin.create_topics([NewTopic(TOPIC, num_partitions=4, replication_factor=1)]).values():
            future.result(30)


def stop() -> None:
    sh("docker", "rm", "-f", PG, RD, RP, check=False)


def container_of(backend: str) -> str:
    return {"pg": PG, "redis": RD, "kafka": RP}[backend]


def mem_mib(backend: str) -> float:
    out = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container_of(backend))
    used = out.split("/")[0].strip()
    m = re.match(r"([\d.]+)(\w+)", used)
    assert m
    return round(
        float(m.group(1)) * {"GiB": 1024, "MiB": 1, "KiB": 1 / 1024, "B": 1 / 1048576}.get(m.group(2), 1), 1
    )


# --- 적재 ---


def produce(backend: str, events: int) -> dict[str, Any]:
    port = PORTS[backend]
    started = time.time()
    if backend == "pg":
        with psycopg.connect(f"postgresql://postgres:x@127.0.0.1:{port}/postgres", autocommit=True) as c:
            c.execute("CREATE TABLE ev (id bigserial PRIMARY KEY, body bytea NOT NULL)")
            c.execute("CREATE TABLE consumer_offset (name text PRIMARY KEY, last_id bigint NOT NULL)")
            batch = 10000
            for lo in range(0, events, batch):
                with c.cursor() as cur, cur.copy("COPY ev (body) FROM STDIN (FORMAT binary)") as copy:
                    copy.set_types(["bytea"])
                    for i in range(lo, min(lo + batch, events)):
                        copy.write_row((payload(i),))
    elif backend == "redis":
        import redis

        r = redis.Redis(port=port)
        pipe = r.pipeline(transaction=False)
        for i in range(events):
            pipe.xadd(STREAM, {"b": payload(i)})
            if i % 2000 == 1999:
                pipe.execute()
        pipe.execute()
    else:
        from confluent_kafka import Producer

        p = Producer({"bootstrap.servers": f"127.0.0.1:{port}", "acks": "all", "linger.ms": 20, "batch.size": 262144,
                      "queue.buffering.max.messages": 1000000})  # fmt: skip
        for i in range(events):
            while True:
                try:
                    p.produce(TOPIC, payload(i), key=str(i % 97).encode())
                    break
                except BufferError:
                    p.poll(0.1)
            if i % 5000 == 0:
                p.poll(0)
        p.flush(300)
    elapsed = time.time() - started
    disk = None
    if backend == "kafka":
        disk = sh("docker", "exec", RP, "du", "-sb", "/var/lib/redpanda/data", check=False).split()[0]
    elif backend == "pg":
        with psycopg.connect(f"postgresql://postgres:x@127.0.0.1:{port}/postgres") as c:
            disk = c.execute("SELECT pg_total_relation_size('ev')").fetchone()[0]
    return {
        "events": events,
        "seconds": round(elapsed, 2),
        "rate_per_s": round(events / elapsed),
        "mem_mib": mem_mib(backend),
        "disk_bytes": disk,
    }


# --- 소비자 프로세스 ---


def consume(backend: str, name: str, kind: str, group: str, events: int, queue: Any, stop_after: int | None,
            expect_total: bool = True) -> None:  # fmt: skip
    port = PORTS[backend]
    algo = Algorithm(kind)
    seen: list[int] = []
    started = time.time()
    gaps: list[float] = []
    last = time.time()
    track = not expect_total
    if backend == "pg":
        c = psycopg.connect(f"postgresql://postgres:x@127.0.0.1:{port}/postgres", autocommit=True)
        cursor_id = 0
        while True:
            rows = c.execute(
                "SELECT id, body FROM ev WHERE id > %s ORDER BY id LIMIT 20000", (cursor_id,)
            ).fetchall()
            if not rows:
                break
            for _, body in rows:
                algo.feed(bytes(body))
            cursor_id = rows[-1][0]
            c.execute("INSERT INTO consumer_offset VALUES (%s, %s) ON CONFLICT (name) DO UPDATE SET last_id = EXCLUDED.last_id",
                      (group + ":" + name, cursor_id))  # fmt: skip
    elif backend == "redis":
        import redis

        r = redis.Redis(port=port)
        try:
            r.xgroup_create(STREAM, group, id="0")
        except redis.ResponseError:
            pass
        idle = 0
        while algo.n < events and idle < 40:
            claimed = r.xautoclaim(STREAM, group, name, min_idle_time=3000, start_id="0-0", count=2000)
            entries = claimed[1] if claimed and claimed[1] else []
            if not entries:
                got = r.xreadgroup(group, name, {STREAM: ">"}, count=2000, block=250)
                entries = got[0][1] if got else []
            if not entries:
                idle += 1
                continue
            idle = 0
            ids = []
            for eid, f in entries:
                algo.feed(f[b"b"])
                ids.append(eid)
                if track:
                    seen.append(json.loads(f[b"b"])["i"])
            r.xack(STREAM, group, *ids)
            now = time.time()
            gaps.append(now - last)
            last = now
            if stop_after and algo.n >= stop_after:
                import os

                queue.put({"name": name, "kind": kind, "group": group, "n": algo.n, "seconds": 0, "table": 0,
                           "seen": seen, "max_gap_s": None})  # fmt: skip
                queue.close()
                queue.join_thread()
                os._exit(9)  # 강제 종료 (확인 전 항목은 소비자 그룹에 남음)
    else:
        from confluent_kafka import Consumer

        cons = Consumer({"bootstrap.servers": f"127.0.0.1:{port}", "group.id": group, "enable.auto.commit": False,
                         "auto.offset.reset": "earliest", "session.timeout.ms": 6000, "heartbeat.interval.ms": 1000,
                         "partition.assignment.strategy": "cooperative-sticky"})  # fmt: skip
        cons.subscribe([TOPIC])
        idle = 0
        while algo.n < events and idle < 40:
            msgs = cons.consume(num_messages=2000, timeout=0.5)
            good = [m for m in msgs if m.error() is None]
            if not good:
                idle += 1
                continue
            idle = 0
            for m in good:
                algo.feed(m.value())
                if track:
                    seen.append(json.loads(m.value())["i"])
            cons.commit(asynchronous=False)
            now = time.time()
            gaps.append(now - last)
            last = now
            if stop_after and algo.n >= stop_after:
                import os

                queue.put({"name": name, "kind": kind, "group": group, "n": algo.n, "seconds": 0, "table": 0,
                           "seen": seen, "max_gap_s": None})  # fmt: skip
                queue.close()
                queue.join_thread()
                os._exit(9)
        cons.close()
    queue.put({"name": name, "kind": kind, "group": group, "n": algo.n, "seconds": round(time.time() - started, 2),
               "table": len(algo.table), "seen": seen if track else None, "max_gap_s": round(max(gaps), 2) if gaps else None})  # fmt: skip


def run_parallel(backend: str, specs: list[tuple[str, str, str]], events: int) -> list[dict[str, Any]]:
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=consume, args=(backend, n, k, g, events, q, None)) for n, k, g in specs]
    started = time.time()
    for p in procs:
        p.start()
    out = [q.get(timeout=1800) for _ in procs]
    for p in procs:
        p.join()
    for o in out:
        o["wall_total_s"] = round(time.time() - started, 2)
    return out


def rebalance(backend: str, events: int) -> dict[str, Any]:
    """소비자 2개로 시작 → 30% 지점에 3번째 합류 → 50% 지점에 1개 강제 종료 후 재시작. 중복·누락·정지 측정."""
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    group = "rebalance"
    members = [
        ctx.Process(target=consume, args=(backend, "r1", "evaluation", group, events, q, None, False)),
        ctx.Process(
            target=consume, args=(backend, "r2", "evaluation", group, events, q, int(events * 0.25), False)
        ),
    ]
    started = time.time()
    for p in members:
        p.start()
    time.sleep(3)
    third = ctx.Process(target=consume, args=(backend, "r3", "evaluation", group, events, q, None, False))
    third.start()
    members[1].join(timeout=600)  # r2 강제 종료(os._exit)
    time.sleep(2)
    restart = ctx.Process(target=consume, args=(backend, "r2b", "evaluation", group, events, q, None, False))
    restart.start()
    results = []
    survivors = [members[0], third, restart]  # r2는 종료 직전 보고
    deadline = time.time() + 900
    while len(results) < 4 and time.time() < deadline:
        try:
            results.append(q.get(timeout=5))
        except Exception:
            pass
    for p in survivors:
        p.join(timeout=30)
        if p.is_alive():
            p.kill()
    seen: list[int] = []
    for r in results:
        seen += r["seen"] or []
    unique = set(seen)
    return {"consumers_reported": [r["name"] for r in results], "processed_total": len(seen), "unique": len(unique),
            "duplicates": len(seen) - len(unique), "missing_among_survivors": events - len(unique),
            "wall_s": round(time.time() - started, 1),
            "max_gap_s": {r["name"]: r["max_gap_s"] for r in results}}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--backend", choices=["pg", "redis", "kafka"], required=True)
    r.add_argument("--events", type=int, default=1_000_000)
    r.add_argument("--skip-rebalance", action="store_true")
    r.add_argument("--out", type=Path, required=True)
    sub.add_parser("cleanup")
    args = parser.parse_args()
    if args.command == "cleanup":
        stop()
        return 0
    result: dict[str, Any] = {"backend": args.backend, "events": args.events}

    def save() -> None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        slim = json.loads(json.dumps(result, default=str))
        for key in ("B_single", "B_three_independent", "C_replay_new_algorithm"):
            for item in slim.get(key, []):
                item.pop("seen", None)
        args.out.write_text(json.dumps(slim, indent=1) + "\n", encoding="utf-8")

    try:
        start(args.backend)
        result["A_produce"] = produce(args.backend, args.events)
        save()
        result["B_single"] = run_parallel(args.backend, [("s1", "analysis", "g-single")], args.events)
        save()
        result["B_three_independent"] = run_parallel(
            args.backend,
            [
                ("a1", "analysis", "g-analysis"),
                ("i1", "indexing", "g-indexing"),
                ("e1", "evaluation", "g-evaluation"),
            ],
            args.events,
        )
        result["B_mem_mib_after"] = mem_mib(args.backend)
        save()
        result["C_replay_new_algorithm"] = run_parallel(
            args.backend, [("n1", "new-algorithm", "g-new")], args.events
        )
        if args.backend != "pg" and not args.skip_rebalance:
            result["D_rebalance"] = rebalance(args.backend, args.events)
    finally:
        stop()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for key in ("B_single", "B_three_independent", "C_replay_new_algorithm"):
        for item in result.get(key, []):
            item.pop("seen", None)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
