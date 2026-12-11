#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["boto3>=1.35", "psycopg[binary]>=3.2", "redis>=5.0", "confluent-kafka>=2.6"]
# ///
"""큐·설정 저장소 대체 후보 실측 (ADR-0079·EXP-0105, Kafka 확장 ADR-0084·EXP-0110).

실행 중인 Compose 스택의 실제 구성 요소(Floci SQS·SSM, PostgreSQL, Redis)를 같은 호스트 클라이언트에서
같은 메시지 크기·건수로 비교한다. 장애 주입 없음. 모든 임시 객체는 이름 접두사 `bench_`와 실행 태그를
가지며 종료 시 이 실행이 만든 것만 지운다 (`cleanup`은 접두사가 `bench_`인 잔여물만 대상).

의존성은 PEP 723 인라인 메타데이터로 선언하므로 저장소 manifest를 바꾸지 않는다.

    uv run --script experiments/tools/queue_bench.py all --out docs/evidence/2026-12-11/aws-review
    uv run --script experiments/tools/queue_bench.py summary --out docs/evidence/2026-12-11/aws-review

측정 한계: 클라이언트는 호스트 Python 스레드(GIL), 서버는 Colima VM의 컨테이너. 절대값은 Java 서비스의
값이 아니며, 같은 클라이언트가 세 후보를 같은 조건으로 호출한 상대 비교만 의미가 있다.

Kafka 확장 (`kafka` 명령, EXP-0110): 버려지는 컨테이너 `bench-kafka`(Apache Kafka KRaft 단일 브로커),
`bench-redpanda`, `bench-redis`를 `docker run -d --rm -m 1g`로 띄워 SQS(Floci)·Redis Streams·PG outbox와
같은 하네스로 비교한다. 컨테이너와 `bench_` 토픽은 종료 시 반드시 제거한다. 저장소 Compose는 건드리지 않는다.

    uv run --script experiments/tools/queue_bench.py kafka --out docs/evidence/2026-12-12/kafka-vs-sqs
    uv run --script experiments/tools/queue_bench.py kafka-summary --out docs/evidence/2026-12-12/kafka-vs-sqs
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import boto3
import psycopg
import redis
from botocore.config import Config
from confluent_kafka import Consumer, KafkaError, Producer, TopicPartition
from confluent_kafka import KafkaException as KafkaClientError
from confluent_kafka.admin import AdminClient, NewTopic, OffsetSpec

AWS_ENDPOINT = os.getenv("BENCH_AWS_ENDPOINT", "http://127.0.0.1:4566")
PG_ADMIN_DSN = os.getenv(
    "BENCH_PG_DSN", "host=127.0.0.1 port=5432 user=postgres password=postgres dbname=postgres"
)
REDIS_HOST = os.getenv("BENCH_REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.getenv("BENCH_REDIS_PORT", "6379"))
PREFIX = "bench_"
DOCKER_CONTAINERS = ["aiops-floci-1", "aiops-redis-1", "aiops-postgres-1"]
KAFKA_BOOTSTRAP = os.getenv("BENCH_KAFKA_BOOTSTRAP", "127.0.0.1:19092")
REDPANDA_BOOTSTRAP = os.getenv("BENCH_REDPANDA_BOOTSTRAP", "127.0.0.1:19094")


def now_ns() -> int:
    return time.perf_counter_ns()


def percentile(values: list[float], q: float) -> float | None:
    """nearest-rank 백분위수 (값 없으면 None)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def dist_ms(values_ns: list[int]) -> dict[str, float | None]:
    ms = [v / 1e6 for v in values_ns]
    if not ms:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None, "mean": None}
    return {
        "n": len(ms),
        "p50": round(percentile(ms, 0.50), 3),
        "p95": round(percentile(ms, 0.95), 3),
        "p99": round(percentile(ms, 0.99), 3),
        "max": round(max(ms), 3),
        "mean": round(statistics.fmean(ms), 3),
    }


# ---------------------------------------------------------------------------
# 메시지
# ---------------------------------------------------------------------------


def make_body(seq: int, event_id: str, size: int, mode: str = "ok") -> str:
    """ModelUsageRecorded v1 형태(계약 필드 전부)에 bench 전용 필드를 payload에 더하고 pad로 크기를 맞춘다."""
    event = {
        "event_id": event_id,
        "event_type": "ModelUsageRecorded",
        "schema_version": 1,
        "occurred_at": "2026-12-11T00:00:00Z",
        "producer": "llm-gateway",
        "payload": {
            "invocation_id": str(uuid.uuid4()),
            "run_id": str(uuid.uuid4()),
            "reservation_id": str(uuid.uuid4()),
            "workspace_id": str(uuid.uuid4()),
            "request_model": "aiops-chat-small",
            "response_model": "qwen2.5:0.5b",
            "input_tokens": 120,
            "output_tokens": 45,
            "bench_seq": seq,
            "bench_mode": mode,
            "pad": "",
        },
    }
    raw = json.dumps(event, separators=(",", ":"))
    pad = max(0, size - len(raw.encode()))
    event["payload"]["pad"] = "x" * pad
    return json.dumps(event, separators=(",", ":"))


def parse_body(body: str) -> tuple[int, str, str]:
    event = json.loads(body)
    return event["payload"]["bench_seq"], event["event_id"], event["payload"]["bench_mode"]


@dataclass
class Delivery:
    handle: Any
    body: str
    count: int = 1


# ---------------------------------------------------------------------------
# 후보 구현
# ---------------------------------------------------------------------------


class SqsQueue:
    """Floci SQS (현행). 운영 경로와 같은 표준 큐 + VisibilityTimeout + RedrivePolicy."""

    label = "sqs"

    def __init__(self, tag: str, name: str = "q") -> None:
        self.base = f"{PREFIX}{name}_{tag}"
        self.client = boto3.client(
            "sqs",
            endpoint_url=AWS_ENDPOINT,
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
            config=Config(max_pool_connections=32, retries={"max_attempts": 1}),
        )
        self.url = ""
        self.dlq_url = ""
        self.arn = ""
        self.dlq_arn = ""
        self.fifo = False
        self.created: list[str] = []

    def setup(self, visibility: int = 30, max_receive: int | None = None, fifo: bool = False) -> None:
        self.fifo = fifo
        suffix = ".fifo" if fifo else ""
        fifo_attrs = {"FifoQueue": "true"} if fifo else {}
        attrs = {"VisibilityTimeout": str(visibility), **fifo_attrs}
        if max_receive is not None:
            self.dlq_url = self.client.create_queue(
                QueueName=f"{self.base}_dlq{suffix}", Attributes=fifo_attrs
            )["QueueUrl"]
            self.created.append(self.dlq_url)
            self.dlq_arn = self.client.get_queue_attributes(
                QueueUrl=self.dlq_url, AttributeNames=["QueueArn"]
            )["Attributes"]["QueueArn"]
            attrs["RedrivePolicy"] = json.dumps(
                {"deadLetterTargetArn": self.dlq_arn, "maxReceiveCount": str(max_receive)}
            )
        self.url = self.client.create_queue(QueueName=f"{self.base}{suffix}", Attributes=attrs)["QueueUrl"]
        self.created.append(self.url)
        self.arn = self.client.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])[
            "Attributes"
        ]["QueueArn"]

    def _entry(self, idx: int, event_id: str, body: str) -> dict[str, Any]:
        entry: dict[str, Any] = {"Id": str(idx), "MessageBody": body}
        if self.fifo:
            entry["MessageGroupId"] = "g"
            entry["MessageDeduplicationId"] = event_id
        return entry

    def send(self, items: list[tuple[str, str]]) -> int:
        if len(items) == 1:
            event_id, body = items[0]
            kwargs: dict[str, Any] = {"QueueUrl": self.url, "MessageBody": body}
            if self.fifo:
                kwargs["MessageGroupId"] = "g"
                kwargs["MessageDeduplicationId"] = event_id
            self.client.send_message(**kwargs)
            return 1
        for start in range(0, len(items), 10):
            chunk = items[start : start + 10]
            response = self.client.send_message_batch(
                QueueUrl=self.url, Entries=[self._entry(i, e, b) for i, (e, b) in enumerate(chunk)]
            )
            if response.get("Failed"):
                raise RuntimeError(f"send_message_batch failed: {response['Failed'][:1]}")
        return len(items)

    def receive(self, max_n: int, wait_s: float) -> list[Delivery]:
        response = self.client.receive_message(
            QueueUrl=self.url,
            MaxNumberOfMessages=min(10, max_n),
            WaitTimeSeconds=int(wait_s),
            MessageSystemAttributeNames=["ApproximateReceiveCount"],
        )
        return [
            Delivery(
                m["ReceiptHandle"], m["Body"], int(m.get("Attributes", {}).get("ApproximateReceiveCount", 1))
            )
            for m in response.get("Messages", [])
        ]

    def ack(self, deliveries: list[Delivery]) -> None:
        if len(deliveries) == 1:
            self.client.delete_message(QueueUrl=self.url, ReceiptHandle=deliveries[0].handle)
            return
        for start in range(0, len(deliveries), 10):
            chunk = deliveries[start : start + 10]
            self.client.delete_message_batch(
                QueueUrl=self.url,
                Entries=[{"Id": str(i), "ReceiptHandle": d.handle} for i, d in enumerate(chunk)],
            )

    def depth(self) -> dict[str, int]:
        attrs = self.client.get_queue_attributes(QueueUrl=self.url, AttributeNames=["All"])["Attributes"]
        return {
            "visible": int(attrs["ApproximateNumberOfMessages"]),
            "in_flight": int(attrs["ApproximateNumberOfMessagesNotVisible"]),
        }

    def dlq_depth(self) -> int:
        attrs = self.client.get_queue_attributes(QueueUrl=self.dlq_url, AttributeNames=["All"])["Attributes"]
        return int(attrs["ApproximateNumberOfMessages"]) + int(attrs["ApproximateNumberOfMessagesNotVisible"])

    def redrive(self) -> int:
        task = self.client.start_message_move_task(SourceArn=self.dlq_arn, DestinationArn=self.arn)
        handle = task["TaskHandle"]
        deadline = time.monotonic() + 30
        moved = 0
        while time.monotonic() < deadline:
            tasks = self.client.list_message_move_tasks(SourceArn=self.dlq_arn).get("Results", [])
            current = next((t for t in tasks if t.get("TaskHandle") == handle), tasks[0] if tasks else {})
            moved = int(current.get("ApproximateNumberOfMessagesMoved", 0))
            if current.get("Status") in {"COMPLETED", "FAILED", "CANCELLED"}:
                break
            time.sleep(0.1)
        return moved

    def teardown(self) -> None:
        for url in reversed(self.created):
            try:
                self.client.delete_queue(QueueUrl=url)
            except Exception as error:  # 정리 실패는 보고만 한다
                print(f"cleanup warning: delete_queue {url}: {error}", file=sys.stderr)
        self.created.clear()


class PgOutbox:
    """PostgreSQL outbox: lease(`visible_at` 갱신) + `FOR UPDATE SKIP LOCKED` 청구. 선택적 LISTEN/NOTIFY."""

    def __init__(
        self,
        dbname: str,
        tag: str,
        poll_ms: float = 20,
        notify: bool = False,
        name: str = "outbox",
        retain: bool = False,
    ) -> None:
        self.retain = retain  # True: 확인 시 DELETE 대신 state=2 (재생 측정용)
        self.dbname = dbname
        self.table = f"{PREFIX}{name}_{tag}"
        self.poll_s = poll_ms / 1000
        self.notify = notify
        self.visibility = 30
        self.max_receive: int | None = None
        self._tl = threading.local()
        self.label = ("pg-notify" if notify else f"pg-poll-{int(poll_ms)}ms") + (
            "-retained" if retain else ""
        )
        self._conns: list[psycopg.Connection] = []
        self._lock = threading.Lock()

    def _dsn(self) -> str:
        return PG_ADMIN_DSN.replace("dbname=postgres", f"dbname={self.dbname}")

    def conn(self) -> psycopg.Connection:
        c = getattr(self._tl, "conn", None)
        if c is None:
            c = psycopg.connect(self._dsn(), autocommit=True)
            if self.notify:
                c.execute(f"LISTEN {self.table}")
            self._tl.conn = c
            with self._lock:
                self._conns.append(c)
        return c

    def setup(self, visibility: int = 30, max_receive: int | None = None, fifo: bool = False) -> None:
        self.visibility = visibility
        self.max_receive = max_receive
        c = self.conn()
        c.execute(
            f"""CREATE TABLE {self.table} (
                id bigserial PRIMARY KEY,
                event_id uuid NOT NULL UNIQUE,
                body text NOT NULL,
                state smallint NOT NULL DEFAULT 0,
                attempts int NOT NULL DEFAULT 0,
                visible_at timestamptz NOT NULL DEFAULT now(),
                created_at timestamptz NOT NULL DEFAULT now())"""
        )
        c.execute(f"CREATE INDEX ON {self.table} (visible_at, id) WHERE state = 0")

    def send(self, items: list[tuple[str, str]]) -> int:
        c = self.conn()
        placeholders = ",".join(["(%s,%s)"] * len(items))
        params: list[Any] = []
        for event_id, body in items:
            params.extend([event_id, body])
        sql = f"INSERT INTO {self.table} (event_id, body) VALUES {placeholders} ON CONFLICT (event_id) DO NOTHING"
        if self.notify:
            with c.transaction():
                cur = c.execute(sql, params)
                c.execute("SELECT pg_notify(%s, '')", (self.table,))
        else:
            cur = c.execute(sql, params)
        return cur.rowcount

    def _claim(self, max_n: int) -> list[Delivery]:
        c = self.conn()
        if self.max_receive is not None:
            c.execute(
                f"UPDATE {self.table} SET state = 1 WHERE state = 0 AND attempts >= %s AND visible_at <= now()",
                (self.max_receive,),
            )
        rows = c.execute(
            f"""UPDATE {self.table} SET visible_at = now() + make_interval(secs => %s), attempts = attempts + 1
                WHERE id IN (SELECT id FROM {self.table} WHERE state = 0 AND visible_at <= now()
                             ORDER BY id FOR UPDATE SKIP LOCKED LIMIT %s)
                RETURNING id, body, attempts""",
            (self.visibility, max_n),
        ).fetchall()
        return [Delivery(r[0], r[1], r[2]) for r in rows]

    def receive(self, max_n: int, wait_s: float) -> list[Delivery]:
        deadline = time.monotonic() + wait_s
        while True:
            got = self._claim(max_n)
            if got or time.monotonic() >= deadline:
                return got
            remaining = max(0.0, deadline - time.monotonic())
            if self.notify:
                for _ in self.conn().notifies(timeout=min(remaining, 1.0), stop_after=1):
                    break
            else:
                time.sleep(min(self.poll_s, remaining))

    def ack(self, deliveries: list[Delivery]) -> None:
        ids = [d.handle for d in deliveries]
        if self.retain:
            self.conn().execute(f"UPDATE {self.table} SET state = 2 WHERE id = ANY(%s)", (ids,))
        else:
            self.conn().execute(f"DELETE FROM {self.table} WHERE id = ANY(%s)", (ids,))

    def depth(self) -> dict[str, int]:
        row = (
            self.conn()
            .execute(
                f"""SELECT count(*) FILTER (WHERE state = 0 AND visible_at <= now()),
                       count(*) FILTER (WHERE state = 0 AND visible_at > now()) FROM {self.table}"""
            )
            .fetchone()
        )
        return {"visible": row[0], "in_flight": row[1]}

    def dlq_depth(self) -> int:
        return self.conn().execute(f"SELECT count(*) FROM {self.table} WHERE state = 1").fetchone()[0]

    def redrive(self) -> int:
        return (
            self.conn()
            .execute(f"UPDATE {self.table} SET state = 0, attempts = 0, visible_at = now() WHERE state = 1")
            .rowcount
        )

    def table_stats(self) -> dict[str, int]:
        c = self.conn()
        row = c.execute(
            "SELECT n_live_tup, n_dead_tup FROM pg_stat_user_tables WHERE relname = %s", (self.table,)
        ).fetchone()
        size = c.execute("SELECT pg_total_relation_size(%s::regclass)", (self.table,)).fetchone()[0]
        return {"n_live_tup": row[0] if row else -1, "n_dead_tup": row[1] if row else -1, "total_bytes": size}

    def teardown(self) -> None:
        with self._lock:
            conns = list(self._conns)
            self._conns.clear()
        for c in conns:
            try:
                c.close()
            except Exception as error:
                print(f"cleanup warning: pg close: {error}", file=sys.stderr)


class RedisStream:
    """Redis Streams + consumer group. 재전달은 XAUTOCLAIM(min-idle), 전달 횟수는 XPENDING."""

    label = "redis-streams"

    def __init__(self, tag: str, name: str = "stream", retain: bool = False) -> None:
        self.key = f"{PREFIX}{name}:{tag}"
        self.dlq_key = f"{self.key}:dlq"
        self.retain = retain  # True: 확인 뒤에도 항목 보존 (재생 측정용, 기본은 XDEL)
        self.label = "redis-streams-retained" if retain else "redis-streams"
        self.group = "bench_group"
        self.client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True, max_connections=32)
        self.vis_ms = 0
        self.max_receive: int | None = None
        self._moved_dead = 0

    def setup(self, visibility: int = 30, max_receive: int | None = None, fifo: bool = False) -> None:
        self.vis_ms = visibility * 1000
        self.max_receive = max_receive
        self.client.xgroup_create(self.key, self.group, id="$", mkstream=True)

    def consumer(self) -> str:
        return threading.current_thread().name

    def send(self, items: list[tuple[str, str]]) -> int:
        if len(items) == 1:
            self.client.xadd(self.key, {"event_id": items[0][0], "body": items[0][1]})
        else:
            pipe = self.client.pipeline(transaction=False)
            for event_id, body in items:
                pipe.xadd(self.key, {"event_id": event_id, "body": body})
            pipe.execute()
        return len(items)

    def _delivery_count(self, entry_id: str) -> int:
        rows = self.client.xpending_range(self.key, self.group, min=entry_id, max=entry_id, count=1)
        return int(rows[0]["times_delivered"]) if rows else 1

    def receive(self, max_n: int, wait_s: float) -> list[Delivery]:
        out: list[Delivery] = []
        if self.max_receive is not None or self.vis_ms and self.vis_ms < 10_000:
            claimed = self.client.xautoclaim(
                self.key, self.group, self.consumer(), min_idle_time=self.vis_ms, start_id="0-0", count=max_n
            )
            for entry_id, fields in claimed[1]:
                if not fields:
                    continue
                count = self._delivery_count(entry_id)
                if self.max_receive is not None and count > self.max_receive:
                    pipe = self.client.pipeline()
                    pipe.xadd(self.dlq_key, fields)
                    pipe.xack(self.key, self.group, entry_id)
                    pipe.xdel(self.key, entry_id)
                    pipe.execute()
                    continue
                out.append(Delivery(entry_id, fields["body"], count))
        if len(out) < max_n:
            resp = self.client.xreadgroup(
                self.group,
                self.consumer(),
                {self.key: ">"},
                count=max_n - len(out),
                block=max(1, int(wait_s * 1000)) if wait_s > 0 else None,
            )
            for _stream, entries in resp or []:
                out.extend(Delivery(i, f["body"], 1) for i, f in entries)
        return out

    def ack(self, deliveries: list[Delivery]) -> None:
        pipe = self.client.pipeline(transaction=False)
        for d in deliveries:
            pipe.xack(self.key, self.group, d.handle)
            if not self.retain:
                pipe.xdel(self.key, d.handle)
        pipe.execute()

    def depth(self) -> dict[str, int]:
        group = next(g for g in self.client.xinfo_groups(self.key) if g["name"] == self.group)
        return {"visible": int(group.get("lag") or 0), "in_flight": int(group["pending"])}

    def dlq_depth(self) -> int:
        return int(self.client.xlen(self.dlq_key))

    def redrive(self) -> int:
        moved = 0
        for entry_id, fields in self.client.xrange(self.dlq_key):
            self.client.xadd(self.key, fields)
            self.client.xdel(self.dlq_key, entry_id)
            moved += 1
        return moved

    def teardown(self) -> None:
        self.client.delete(self.key, self.dlq_key)
        self.client.close()


class KafkaTopic:
    """Kafka API 브로커(Apache Kafka KRaft, Redpanda)의 토픽 + consumer group (EXP-0110).

    - 생산: 스레드별 `Producer`. `send()`는 `flush()`까지 기다리는 동기 호출(SQS `SendMessageBatch`와 같은 의미).
      첫 항목 값이 파티션 키(`bench_ordering` 계열 시험은 키 지정, 그 밖에는 `event_id`).
    - 소비: 스레드별 `Consumer`(같은 `group.id`), 수동 커밋. `ack()` = 배치 최대 오프셋 + 1 커밋
      (`commit="sync"`: SQS `DeleteMessage`와 같은 동기 확인, `"async"`: 커밋 요청만 보내고 반환).
    - 재전달 시간 제한(visibility timeout)·메시지별 확인·DLQ는 브로커가 제공하지 않는다 (의미 시험 제외).
    """

    def __init__(
        self,
        tag: str,
        flavor: str = "kafka",
        acks: str = "all",
        partitions: int = 4,
        commit: str = "sync",
        bootstrap: str | None = None,
        name: str = "topic",
        group: str | None = None,
        owns_topic: bool = True,
    ) -> None:
        self.tag = tag
        self.flavor = flavor
        self.acks = acks
        self.partitions = partitions
        self.commit = commit
        self.bootstrap = bootstrap or (REDPANDA_BOOTSTRAP if flavor == "redpanda" else KAFKA_BOOTSTRAP)
        self.name = name
        self.topic = f"{PREFIX}{name}_{tag}"
        self.group = group or f"{PREFIX}grp_{tag}"
        self.owns_topic = owns_topic
        self.label = f"{flavor}-acks-{acks}" + ("" if commit == "sync" else f"-{commit}-commit")
        self._tl = threading.local()
        self._lock = threading.Lock()
        self._meta_lock = threading.Lock()
        self._clients: list[Any] = []
        self._assigned: dict[str, set[int]] = {}
        self._admin: AdminClient | None = None
        self._meta: Consumer | None = None

    def clone(self, tag: str) -> KafkaTopic:
        return KafkaTopic(
            tag, self.flavor, self.acks, self.partitions, self.commit, self.bootstrap, self.name
        )

    def with_group(self, group: str) -> KafkaTopic:
        """같은 토픽을 다른 consumer group으로 읽는 보기 (재생 시험). 토픽 소유권 없음."""
        view = KafkaTopic(
            self.tag,
            self.flavor,
            self.acks,
            self.partitions,
            self.commit,
            self.bootstrap,
            self.name,
            group=group,
            owns_topic=False,
        )
        view.topic = self.topic
        return view

    def admin(self) -> AdminClient:
        if self._admin is None:
            self._admin = AdminClient({"log_level": 3, "bootstrap.servers": self.bootstrap})
        return self._admin

    def setup(self, visibility: int = 30, max_receive: int | None = None, fifo: bool = False) -> None:
        futures = self.admin().create_topics(
            [NewTopic(self.topic, num_partitions=self.partitions, replication_factor=1)]
        )
        for future in futures.values():
            future.result(30)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:  # 메타데이터 전파 대기 (첫 발행의 UNKNOWN_TOPIC 방지)
            meta = self.admin().list_topics(self.topic, timeout=10).topics.get(self.topic)
            if meta is not None and meta.error is None and len(meta.partitions) == self.partitions:
                return
            time.sleep(0.05)
        raise RuntimeError(f"topic metadata not ready: {self.topic}")

    # --- 생산 ---
    def _producer(self) -> Producer:
        producer = getattr(self._tl, "producer", None)
        if producer is None:
            producer = Producer(
                {
                    "log_level": 3,
                    "bootstrap.servers": self.bootstrap,
                    "acks": self.acks,
                    "enable.idempotence": self.acks == "all",
                    "linger.ms": 0,
                    "compression.type": "none",
                    "socket.nagle.disable": True,
                    "queue.buffering.max.messages": 1_000_000,
                    "queue.buffering.max.kbytes": 1_048_576,
                }
            )
            self._tl.producer = producer
            with self._lock:
                self._clients.append(producer)
        return producer

    def send(self, items: list[tuple[str, str]]) -> int:
        producer = self._producer()
        errors: list[str] = []

        def on_delivery(err: Any, _msg: Any) -> None:
            if err is not None:
                errors.append(str(err))

        for key, body in items:
            while True:
                try:
                    producer.produce(
                        self.topic, value=body.encode(), key=key.encode(), on_delivery=on_delivery
                    )
                    break
                except BufferError:
                    producer.poll(0.05)
        remaining = producer.flush(60)
        if remaining or errors:
            raise RuntimeError(f"produce failed: undelivered={remaining} errors={errors[:1]}")
        return len(items)

    # --- 소비 ---
    def _consumer(self) -> Consumer:
        consumer = getattr(self._tl, "consumer", None)
        if consumer is None:
            name = threading.current_thread().name

            def on_assign(_c: Any, partitions: list[Any]) -> None:
                with self._lock:
                    self._assigned[name] = {p.partition for p in partitions}

            def on_revoke(_c: Any, _partitions: list[Any]) -> None:
                with self._lock:
                    self._assigned.pop(name, None)

            consumer = Consumer(
                {
                    "log_level": 3,
                    "bootstrap.servers": self.bootstrap,
                    "group.id": self.group,
                    "enable.auto.commit": False,
                    "auto.offset.reset": "earliest",
                    "enable.partition.eof": False,
                    "socket.nagle.disable": True,
                    "session.timeout.ms": 10_000,
                }
            )
            consumer.subscribe([self.topic], on_assign=on_assign, on_revoke=on_revoke)
            self._tl.consumer = consumer
            with self._lock:
                self._clients.append(consumer)
        return consumer

    def wait_ready(self, expected_consumers: int, timeout: float = 30.0) -> float | None:
        """모든 소비자가 파티션을 배정받아 0.3 s 이상 안정될 때까지 대기. 걸린 초 (시간 초과 시 None)."""
        start = time.monotonic()
        stable_since: float | None = None
        while time.monotonic() - start < timeout:
            with self._lock:
                assigned = dict(self._assigned)
            ok = (
                len(assigned) == expected_consumers
                and all(assigned.values())
                and sum(len(v) for v in assigned.values()) == self.partitions
            )
            now = time.monotonic()
            if ok:
                stable_since = stable_since or now
                if now - stable_since >= 0.3:
                    return round(now - start, 3)
            else:
                stable_since = None
            time.sleep(0.05)
        return None

    def receive(self, max_n: int, wait_s: float) -> list[Delivery]:
        consumer = self._consumer()
        out: list[Delivery] = []
        message = consumer.poll(wait_s)
        while message is not None:
            error = message.error()
            if error is not None:
                if error.code() != KafkaError._PARTITION_EOF:
                    raise KafkaClientError(error)
            else:
                out.append(Delivery((message.partition(), message.offset()), message.value().decode(), 1))
            if len(out) >= max_n:
                break
            message = consumer.poll(0)
        return out

    def ack(self, deliveries: list[Delivery]) -> None:
        latest: dict[int, int] = {}
        for d in deliveries:
            partition, offset = d.handle
            latest[partition] = max(latest.get(partition, -1), offset)
        offsets = [TopicPartition(self.topic, part, off + 1) for part, off in latest.items()]
        self._consumer().commit(offsets=offsets, asynchronous=self.commit == "async")

    def depth(self) -> dict[str, int]:
        """consumer lag = Σ(파티션 끝 오프셋 − 커밋 오프셋). 커밋이 없으면 시작 오프셋 기준."""
        with self._meta_lock:
            if self._meta is None:
                self._meta = Consumer(
                    {
                        "log_level": 3,
                        "bootstrap.servers": self.bootstrap,
                        "group.id": self.group,
                        "enable.auto.commit": False,
                    }
                )
            partitions = [TopicPartition(self.topic, i) for i in range(self.partitions)]
            committed = self._meta.committed(partitions, timeout=10)
            latest = self.admin().list_offsets({tp: OffsetSpec.latest() for tp in partitions})
            highs = {tp.partition: future.result(10).offset for tp, future in latest.items()}
        lag = 0
        for tp in committed:
            position = tp.offset if tp.offset >= 0 else 0  # 보존 기간 삭제 없음: 시작 오프셋 0
            lag += max(0, highs[tp.partition] - position)
        return {"visible": lag, "in_flight": 0}

    def dlq_depth(self) -> int:
        raise NotImplementedError("Kafka API는 DLQ를 제공하지 않는다")

    def redrive(self) -> int:
        raise NotImplementedError("Kafka API는 DLQ·redrive를 제공하지 않는다")

    def teardown(self) -> None:
        with self._lock:
            clients = list(self._clients)
            self._clients.clear()
        for client in clients:
            try:
                if isinstance(client, Consumer):
                    client.close()
                else:
                    client.flush(5)
            except Exception as error:
                print(f"cleanup warning: kafka client close: {error}", file=sys.stderr)
        if self._meta is not None:
            try:
                self._meta.close()
            except Exception as error:
                print(f"cleanup warning: kafka meta consumer: {error}", file=sys.stderr)
            self._meta = None
        if self.owns_topic:
            try:
                for future in self.admin().delete_topics([self.topic], operation_timeout=30).values():
                    future.result(30)
            except Exception as error:
                print(f"cleanup warning: delete_topics {self.topic}: {error}", file=sys.stderr)
        try:
            for future in self.admin().delete_consumer_groups([self.group]).values():
                future.result(15)
        except Exception:
            pass  # 그룹이 없거나 비어 있지 않으면 컨테이너 제거 때 함께 사라진다


# ---------------------------------------------------------------------------
# 환경
# ---------------------------------------------------------------------------


class BenchEnv:
    """실행 태그와 PostgreSQL 임시 DB 수명 관리."""

    def __init__(self) -> None:
        self.tag = uuid.uuid4().hex[:8]
        self.dbname = f"{PREFIX}queue_{self.tag}"
        self._created = False

    def __enter__(self) -> BenchEnv:
        with psycopg.connect(PG_ADMIN_DSN, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{self.dbname}"')
        self._created = True
        return self

    def __exit__(self, *exc: object) -> None:
        if self._created:
            with psycopg.connect(PG_ADMIN_DSN, autocommit=True) as admin:
                admin.execute(f'DROP DATABASE IF EXISTS "{self.dbname}" WITH (FORCE)')
            self._created = False

    def candidates(self, scenario: str) -> list[Any]:
        if scenario == "latency":
            return [
                SqsQueue(self.tag),
                RedisStream(self.tag),
                PgOutbox(self.dbname, self.tag, poll_ms=20),
                PgOutbox(self.dbname, self.tag, poll_ms=100),
                PgOutbox(self.dbname, self.tag, notify=True),
            ]
        return [SqsQueue(self.tag), RedisStream(self.tag), PgOutbox(self.dbname, self.tag, poll_ms=20)]


def parse_mib(text: str) -> float:
    """`docker stats` 메모리 표기(`12.3MiB`, `1.2GiB`, `728KiB`, `0B`)를 MiB로."""
    text = text.strip()
    for unit, factor in (
        ("GiB", 1024.0),
        ("MiB", 1.0),
        ("KiB", 1 / 1024),
        ("kB", 1 / 1024),
        ("B", 1 / 1048576),
    ):
        if text.endswith(unit):
            return float(text[: -len(unit)]) * factor
    return float(text)


class DockerSampler:
    """`docker stats --no-stream` 주기 표본의 컨테이너별 최대 CPU%와 최대 메모리(MiB)."""

    def __init__(self, enabled: bool, containers: list[str] | None = None) -> None:
        self.enabled = enabled
        self.containers = containers if containers is not None else list(DOCKER_CONTAINERS)
        self.peak: dict[str, float] = defaultdict(float)
        self.peak_mem_mib: dict[str, float] = defaultdict(float)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> DockerSampler:
        if self.enabled:
            self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self.enabled:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    [
                        "docker",
                        "stats",
                        "--no-stream",
                        "--format",
                        "{{.Name}} {{.CPUPerc}} {{.MemUsage}}",
                        *self.containers,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                ).stdout
                for line in out.splitlines():
                    name, cpu, used, *_rest = line.split()
                    self.peak[name] = max(self.peak[name], float(cpu.rstrip("%")))
                    self.peak_mem_mib[name] = max(self.peak_mem_mib[name], parse_mib(used))
            except (subprocess.SubprocessError, ValueError):
                pass


# ---------------------------------------------------------------------------
# 시나리오: 처리량 (burst)
# ---------------------------------------------------------------------------


@dataclass
class Tally:
    lock: threading.Lock = field(default_factory=threading.Lock)
    unique: set[int] = field(default_factory=set)
    deliveries: int = 0
    errors: list[str] = field(default_factory=list)
    recv_ns: dict[int, int] = field(default_factory=dict)
    ack_ns: dict[int, int] = field(default_factory=dict)
    send_call_ns: list[int] = field(default_factory=list)
    last_ack_ns: int = 0
    recv_order: list[int] = field(default_factory=list)


def consumer_loop(
    backend: Any,
    tally: Tally,
    stop: threading.Event,
    recv_batch: int,
    wait_s: float,
    pause: threading.Event | None = None,
) -> None:
    while not stop.is_set():
        if pause is not None and pause.is_set():  # 소비자 일시 정지 (적체 시험): 수신 호출 자체를 하지 않는다
            time.sleep(0.01)
            continue
        try:
            batch = backend.receive(recv_batch, wait_s)
            if not batch:
                continue
            t_recv = now_ns()
            parsed = [parse_body(d.body) for d in batch]
            backend.ack(batch)
            t_ack = now_ns()
        except Exception as error:
            with tally.lock:
                tally.errors.append(f"consume: {type(error).__name__}: {error}")
            time.sleep(0.05)
            continue
        with tally.lock:
            tally.deliveries += len(batch)
            for seq, _event_id, _mode in parsed:
                tally.recv_order.append(seq)
                tally.unique.add(seq)
                tally.recv_ns.setdefault(seq, t_recv)
                tally.ack_ns[seq] = t_ack
            tally.last_ack_ns = max(tally.last_ack_ns, t_ack)


def run_burst(
    backend: Any,
    n: int,
    size: int,
    producers: int,
    consumers: int,
    batch: int,
    wait_s: float = 1.0,
    keys: int = 0,
) -> dict[str, Any]:
    """keys > 0: 키 `seq % keys` 순서 시험. Kafka는 이 값이 파티션 키, 그 밖의 후보는 키 개념이 없어 무시."""
    items = [(str(uuid.uuid4()), "") for _ in range(n)]
    kafka_keys = keys > 0 and isinstance(backend, KafkaTopic)
    items = [
        (f"k{i % keys}" if kafka_keys else eid, make_body(i, eid, size)) for i, (eid, _) in enumerate(items)
    ]
    backend.setup()
    tally = Tally()
    stop = threading.Event()
    send_start = [0] * n
    prod_done = [0] * producers

    def produce(idx: int) -> None:
        mine = list(range(idx, n, producers))
        for start in range(0, len(mine), batch):
            chunk = mine[start : start + batch]
            t0 = now_ns()
            for seq in chunk:
                send_start[seq] = t0
            try:
                backend.send([items[s] for s in chunk])
            except Exception as error:
                with tally.lock:
                    tally.errors.append(f"produce: {type(error).__name__}: {error}")
                continue
            with tally.lock:
                tally.send_call_ns.append(now_ns() - t0)
        prod_done[idx] = now_ns()

    cons = [
        threading.Thread(target=consumer_loop, args=(backend, tally, stop, batch, wait_s), name=f"bench-c{i}")
        for i in range(consumers)
    ]
    prods = [threading.Thread(target=produce, args=(i,), name=f"bench-p{i}") for i in range(producers)]
    for t in cons:
        t.start()
    group_ready_s = None
    if hasattr(backend, "wait_ready"):  # 소비자 그룹 가입·파티션 배정 완료 대기 (Kafka)
        group_ready_s = backend.wait_ready(consumers)
    else:
        time.sleep(0.2)  # 소비자 연결·구독 준비
    t_start = now_ns()
    for t in prods:
        t.start()
    for t in prods:
        t.join()
    deadline = time.monotonic() + max(120.0, n / 100)
    while time.monotonic() < deadline:
        with tally.lock:
            if len(tally.unique) >= n:
                break
        time.sleep(0.01)
    t_end = tally.last_ack_ns or now_ns()
    stop.set()
    for t in cons:
        t.join(timeout=wait_s + 5)
    leftover = backend.depth()
    extra: dict[str, Any] = {}
    if isinstance(backend, PgOutbox):
        extra["table"] = backend.table_stats()
    unique = len(tally.unique)
    highest = -1
    inversions = 0
    for seq in tally.recv_order:  # 수신 순서가 발행 순서와 어긋난 건수 (생산자 1·소비자 1일 때만 의미)
        if seq < highest:
            inversions += 1
        highest = max(highest, seq)
    key_inversions = None
    if keys > 0:  # 같은 키(seq % keys)의 수신 순서가 발행 순서와 어긋난 건수 (생산자 1일 때만 의미)
        highest_by_key: dict[int, int] = {}
        key_inversions = 0
        for seq in tally.recv_order:
            if seq < highest_by_key.get(seq % keys, -1):
                key_inversions += 1
            highest_by_key[seq % keys] = max(highest_by_key.get(seq % keys, -1), seq)
    return {
        "n": n,
        "size": size,
        "group_ready_s": group_ready_s,
        "keys": keys,
        "key_order_inversions": key_inversions,
        "order_inversions": inversions,
        "producers": producers,
        "consumers": consumers,
        "batch": batch,
        "produce_msgs_per_s": round(n / ((max(prod_done) - t_start) / 1e9), 1),
        "end_to_end_msgs_per_s": round(unique / ((t_end - t_start) / 1e9), 1),
        "elapsed_s": round((t_end - t_start) / 1e9, 3),
        "unique_acked": unique,
        "loss": n - unique,
        "duplicate_deliveries": tally.deliveries - unique,
        "send_call_ms": dist_ms(tally.send_call_ns),
        "errors": len(tally.errors),
        "error_sample": tally.errors[:2],
        "leftover": leftover,
        **extra,
    }


# ---------------------------------------------------------------------------
# 시나리오: 지연 (paced open loop)
# ---------------------------------------------------------------------------


def run_paced(
    backend: Any, n: int, rate: float, size: int, warm: int = 30, wait_s: float = 5.0
) -> dict[str, Any]:
    total = n + warm
    items = [(eid := str(uuid.uuid4()), make_body(i, eid, size)) for i in range(total)]
    backend.setup()
    tally = Tally()
    stop = threading.Event()
    send_start = [0] * total
    consumer = threading.Thread(
        target=consumer_loop, args=(backend, tally, stop, 10, wait_s), name="bench-c0"
    )
    consumer.start()
    if hasattr(backend, "wait_ready"):
        backend.wait_ready(1)
    else:
        time.sleep(0.3)
    interval = 1.0 / rate
    t0 = time.perf_counter()
    lag_ns: list[int] = []
    for i in range(total):
        target = t0 + i * interval
        while True:
            remaining = target - time.perf_counter()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 0.002))
        send_start[i] = now_ns()
        lag_ns.append(int((time.perf_counter() - target) * 1e9))
        try:
            backend.send([items[i]])
        except Exception as error:
            tally.errors.append(f"produce: {type(error).__name__}: {error}")
            continue
        tally.send_call_ns.append(now_ns() - send_start[i])
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and len(tally.unique) < total:
        time.sleep(0.01)
    stop.set()
    consumer.join(timeout=wait_s + 5)
    seqs = range(warm, total)
    recv = [tally.recv_ns[s] - send_start[s] for s in seqs if s in tally.recv_ns]
    done = [tally.ack_ns[s] - send_start[s] for s in seqs if s in tally.ack_ns]
    return {
        "n": n,
        "rate_per_s": rate,
        "size": size,
        "unique_acked": len(tally.unique),
        "loss": total - len(tally.unique),
        "duplicate_deliveries": tally.deliveries - len(tally.unique),
        "send_call_ms": dist_ms(tally.send_call_ns[warm:]),
        "publish_to_receive_ms": dist_ms(recv),
        "publish_to_ack_ms": dist_ms(done),
        "pacing_lag_ms": dist_ms(lag_ns),
        "errors": len(tally.errors),
        "error_sample": tally.errors[:2],
    }


# ---------------------------------------------------------------------------
# 시나리오: 의미 (재전달, 독극물→DLQ, redrive, 관측 호출, 중복 발행)
# ---------------------------------------------------------------------------


def run_semantics(backend: Any, visibility: int = 2, max_receive: int = 3) -> dict[str, Any]:
    ok_n, flaky_n, poison_n = 60, 20, 5
    modes = ["ok"] * ok_n + ["flaky"] * flaky_n + ["poison"] * poison_n
    items = [(eid := str(uuid.uuid4()), make_body(i, eid, 512, mode)) for i, mode in enumerate(modes)]
    backend.setup(visibility=visibility, max_receive=max_receive)
    for start in range(0, len(items), 10):
        backend.send(items[start : start + 10])
    t0 = time.monotonic()
    log: dict[int, list[tuple[float, int]]] = defaultdict(list)
    processed: dict[int, int] = defaultdict(int)
    mode_of = {i: m for i, m in enumerate(modes)}
    dlq_seen_at: float | None = None
    next_dlq_check = 0.0
    while time.monotonic() - t0 < 90:
        batch = backend.receive(10, 1)
        t = time.monotonic() - t0
        for d in batch:
            seq, _eid, mode = parse_body(d.body)
            log[seq].append((t, d.count))
            if mode == "poison":
                continue
            if mode == "flaky" and len(log[seq]) == 1:
                continue
            processed[seq] += 1
            backend.ack([d])
        if t >= next_dlq_check:
            next_dlq_check = t + 0.5
            if dlq_seen_at is None and backend.dlq_depth() >= poison_n:
                dlq_seen_at = t
        done = sum(1 for s, m in mode_of.items() if m != "poison" and processed[s] >= 1)
        if done == ok_n + flaky_n and dlq_seen_at is not None:
            break
    redelivery_s = [
        log[s][1][0] - log[s][0][0] for s, m in mode_of.items() if m == "flaky" and len(log[s]) >= 2
    ]
    poison_seqs = [s for s, m in mode_of.items() if m == "poison"]
    poison_deliveries = [len(log[s]) for s in poison_seqs]
    poison_first = min((log[s][0][0] for s in poison_seqs if log[s]), default=None)
    backend_counts_ok = all(
        [c for _, c in log[s]] == list(range(1, len(log[s]) + 1)) for s in poison_seqs if log[s]
    )
    dlq_count = backend.dlq_depth()
    # 관측 호출 비용
    depth_ns: list[int] = []
    for _ in range(20):
        t = now_ns()
        backend.depth()
        depth_ns.append(now_ns() - t)
    # redrive
    t_r = now_ns()
    moved = backend.redrive()
    redrive_s = (now_ns() - t_r) / 1e9
    reprocessed = 0
    deadline = time.monotonic() + 30
    while reprocessed < poison_n and time.monotonic() < deadline:
        for d in backend.receive(10, 1):
            backend.ack([d])
            reprocessed += 1
    return {
        "visibility_s": visibility,
        "max_receive": max_receive,
        "normal_acked": sum(1 for s, m in mode_of.items() if m == "ok" and processed[s] >= 1),
        "flaky_acked": sum(1 for s, m in mode_of.items() if m == "flaky" and processed[s] >= 1),
        "flaky_redelivery_s": {
            "n": len(redelivery_s),
            "min": round(min(redelivery_s), 3) if redelivery_s else None,
            "median": round(statistics.median(redelivery_s), 3) if redelivery_s else None,
            "max": round(max(redelivery_s), 3) if redelivery_s else None,
        },
        "poison_deliveries_each": poison_deliveries,
        "poison_receive_count_monotonic": backend_counts_ok,
        "time_to_dlq_s_since_first_poison_delivery": (
            round(dlq_seen_at - poison_first, 3)
            if dlq_seen_at is not None and poison_first is not None
            else None
        ),
        "dlq_count": dlq_count,
        "redrive_moved": moved,
        "redrive_s": round(redrive_s, 3),
        "redrive_reprocessed": reprocessed,
        "duplicate_processing_after_ack": sum(1 for v in processed.values() if v > 1),
        "depth_probe_ms": dist_ms(depth_ns),
    }


def run_dedupe(backend: Any, fifo: bool = False, n: int = 100) -> dict[str, Any]:
    """생산자 재시도로 같은 event_id를 두 번 발행했을 때 전달 수."""
    backend.setup(fifo=fifo)
    items = [(eid := str(uuid.uuid4()), make_body(i, eid, 512)) for i in range(n)]
    inserted = 0
    for item in items:
        inserted += backend.send([item])
    for item in items:  # 재시도 발행
        inserted += backend.send([item])
    seen: dict[str, int] = defaultdict(int)
    idle_until = time.monotonic() + 3
    while time.monotonic() < idle_until:
        batch = backend.receive(10, 1)
        if batch:
            idle_until = time.monotonic() + 3
        for d in batch:
            seen[parse_body(d.body)[1]] += 1
        if batch:
            backend.ack(batch)
    return {
        "published_calls": n * 2,
        "accepted_rows_or_calls": inserted,
        "delivered_total": sum(seen.values()),
        "distinct_event_ids": len(seen),
        "event_ids_delivered_twice": sum(1 for v in seen.values() if v > 1),
        "fifo": fifo,
    }


# ---------------------------------------------------------------------------
# 시나리오: 설정 읽기 (SSM GetParameter vs PostgreSQL vs Redis vs 파일)
# ---------------------------------------------------------------------------


def run_config_read(
    env: BenchEnv, reads: int = 1000, concurrent_threads: int = 8, concurrent_reads: int = 2000
) -> dict[str, Any]:
    names = [f"/{PREFIX}cfg/{env.tag}/p{i}" for i in range(8)]
    ssm = boto3.client(
        "ssm",
        endpoint_url=AWS_ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=Config(max_pool_connections=32, retries={"max_attempts": 1}),
    )
    rds = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    tmp = Path(f"/tmp/{PREFIX}cfg_{env.tag}")
    tmp.mkdir(parents=True, exist_ok=True)
    table = f"{PREFIX}config_{env.tag}"
    pg = psycopg.connect(PG_ADMIN_DSN.replace("dbname=postgres", f"dbname={env.dbname}"), autocommit=True)
    try:
        pg.execute(
            f"CREATE TABLE {table} (name text PRIMARY KEY, value text NOT NULL, version int NOT NULL DEFAULT 1)"
        )
        for i, name in enumerate(names):
            value = f"{i + 1}s"
            ssm.put_parameter(Name=name, Value=value, Type="String")
            pg.execute(f"INSERT INTO {table} (name, value) VALUES (%s, %s)", (name, value))
            rds.set(f"{PREFIX}cfg:{env.tag}:{name}", value)
            (tmp / f"p{i}").write_text(value)

        def timed(fn: Any) -> list[int]:
            out: list[int] = []
            for i in range(reads):
                t = now_ns()
                fn(i % 8)
                out.append(now_ns() - t)
            return out

        for i in range(50):  # 워밍업
            ssm.get_parameter(Name=names[i % 8])
            pg.execute(f"SELECT value FROM {table} WHERE name = %s", (names[i % 8],)).fetchone()
            rds.get(f"{PREFIX}cfg:{env.tag}:{names[i % 8]}")
        sel = f"SELECT value FROM {table} WHERE name = %s"
        results = {
            "ssm_get_parameter_ms": dist_ms(
                timed(lambda i: ssm.get_parameter(Name=names[i])["Parameter"]["Value"])
            ),
            "postgres_select_ms": dist_ms(timed(lambda i: pg.execute(sel, (names[i],)).fetchone()[0])),
            "redis_get_ms": dist_ms(timed(lambda i: rds.get(f"{PREFIX}cfg:{env.tag}:{names[i]}"))),
            "file_read_ms": dist_ms(timed(lambda i: (tmp / f"p{i}").read_text())),
        }

        # 새 클라이언트로 첫 호출 (연결 수립 포함). SDK 클라이언트 재사용 여부 비교
        cold: list[int] = []
        for _ in range(30):
            t = now_ns()
            c = boto3.client(
                "ssm",
                endpoint_url=AWS_ENDPOINT,
                region_name="us-east-1",
                aws_access_key_id="test",
                aws_secret_access_key="test",
            )
            c.get_parameter(Name=names[0])
            cold.append(now_ns() - t)
        results["ssm_new_client_first_call_ms"] = dist_ms(cold)

        # 쓰기 직후 읽기 일관성 (같은 클라이언트)
        stale = 0
        for i in range(300):
            value = f"{i + 100}s"
            ssm.put_parameter(Name=names[0], Value=value, Type="String", Overwrite=True)
            if ssm.get_parameter(Name=names[0])["Parameter"]["Value"] != value:
                stale += 1
        results["ssm_read_after_write_stale_of_300"] = stale

        # 동시 읽기: 표준 처리량 한도(40 TPS)를 에뮬레이터가 강제하는지
        errors: list[str] = []
        per_thread = concurrent_reads // concurrent_threads

        def hammer() -> None:
            for j in range(per_thread):
                try:
                    ssm.get_parameter(Name=names[j % 8])
                except Exception as error:
                    errors.append(type(error).__name__)

        threads = [threading.Thread(target=hammer) for _ in range(concurrent_threads)]
        t0 = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        wall = time.perf_counter() - t0
        results["ssm_concurrent"] = {
            "threads": concurrent_threads,
            "reads": per_thread * concurrent_threads,
            "reads_per_s": round(per_thread * concurrent_threads / wall, 1),
            "errors": len(errors),
            "error_types": sorted(set(errors)),
            "above_aws_default_40_tps": per_thread * concurrent_threads / wall > 40,
        }
        return results
    finally:
        try:
            ssm.delete_parameters(Names=names)
        except Exception as error:
            print(f"cleanup warning: ssm delete_parameters: {error}", file=sys.stderr)
        for name in names:
            rds.delete(f"{PREFIX}cfg:{env.tag}:{name}")
        rds.close()
        pg.close()
        for f in tmp.glob("p*"):
            f.unlink()
        tmp.rmdir()


# ---------------------------------------------------------------------------
# 실행기
# ---------------------------------------------------------------------------


def environment_snapshot() -> dict[str, Any]:
    def sh(cmd: list[str]) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
        except (subprocess.SubprocessError, OSError) as error:
            return f"unavailable: {error}"

    return {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "boto3": boto3.__version__,
        "psycopg": psycopg.__version__,
        "redis_py": redis.__version__,
        "floci_image": sh(["docker", "inspect", "-f", "{{.Config.Image}}", "aiops-floci-1"]),
        "redis_image": sh(["docker", "inspect", "-f", "{{.Config.Image}}", "aiops-redis-1"]),
        "postgres_image": sh(["docker", "inspect", "-f", "{{.Config.Image}}", "aiops-postgres-1"]),
        "floci_storage_mode_env": sh(
            ["docker", "exec", "aiops-floci-1", "sh", "-c", "env | grep FLOCI_STORAGE || true"]
        ),
        "redis_appendfsync": sh(
            ["docker", "exec", "aiops-redis-1", "redis-cli", "config", "get", "appendfsync"]
        ),
        "redis_appendonly": sh(
            ["docker", "exec", "aiops-redis-1", "redis-cli", "config", "get", "appendonly"]
        ),
        "postgres_synchronous_commit": sh(
            [
                "docker",
                "exec",
                "aiops-postgres-1",
                "psql",
                "-U",
                "postgres",
                "-Atc",
                "show synchronous_commit",
            ]
        ),
        "postgres_fsync": sh(
            ["docker", "exec", "aiops-postgres-1", "psql", "-U", "postgres", "-Atc", "show fsync"]
        ),
        "uptime": sh(["uptime"]),
        "docker_stats_before": sh(
            [
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}",
                *DOCKER_CONTAINERS,
            ]
        ),
    }


def write_record(out: Path, scenario: str, record: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"raw-{scenario}.jsonl").open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def guarded(env: BenchEnv, backend: Any, fn: Any) -> dict[str, Any]:
    try:
        return fn()
    except Exception as error:
        return {"fatal": f"{type(error).__name__}: {error}"}
    finally:
        backend.teardown()


def cmd_latency(env: BenchEnv, out: Path, repeats: int, n: int, rate: float) -> None:
    for size in (512, 4096):
        for rep in range(repeats):
            for backend in env.candidates("latency"):
                env_tag = f"{env.tag}_{rep}_{size}_{backend.label.replace('-', '')}"
                backend = rebuild(backend, env, env_tag)
                result = guarded(env, backend, lambda b=backend, sz=size: run_paced(b, n, rate, sz))
                record = {"scenario": "latency", "backend": backend.label, "repeat": rep, **result}
                write_record(out, "latency", record)
                p = result.get("publish_to_receive_ms") or {}
                print(
                    f"latency size={size} rep={rep} {backend.label}: recv p50={p.get('p50')} p95={p.get('p95')} loss={result.get('loss')}",
                    flush=True,
                )


def rebuild(backend: Any, env: BenchEnv, tag: str) -> Any:
    """반복마다 새 이름의 큐·스트림·테이블 (이름 충돌과 이전 반복 영향 제거)."""
    if isinstance(backend, SqsQueue):
        return SqsQueue(tag)
    if isinstance(backend, RedisStream):
        return RedisStream(tag, retain=backend.retain)
    if isinstance(backend, KafkaTopic):
        return backend.clone(tag)
    return PgOutbox(
        env.dbname, tag, poll_ms=backend.poll_s * 1000, notify=backend.notify, retain=backend.retain
    )


def cmd_throughput(env: BenchEnv, out: Path, repeats: int, n: int, sample: bool) -> None:
    grid = [(1, 1, 1), (1, 1, 10), (4, 4, 1), (4, 4, 10)]
    for size in (512, 4096):
        for producers, consumers, batch in grid:
            for rep in range(repeats):
                for backend in env.candidates("throughput"):
                    backend = rebuild(backend, env, f"{env.tag}_{size}_{producers}{consumers}{batch}_{rep}")
                    with DockerSampler(sample) as sampler:
                        result = guarded(
                            env,
                            backend,
                            lambda b=backend, sz=size, p=producers, c=consumers, bt=batch: run_burst(
                                b, n, sz, p, c, bt
                            ),
                        )
                    record = {
                        "scenario": "throughput",
                        "backend": backend.label,
                        "repeat": rep,
                        "peak_cpu_percent": dict(sampler.peak),
                        **result,
                    }
                    write_record(out, "throughput", record)
                    print(
                        f"throughput size={size} P{producers}C{consumers}b{batch} rep={rep} {backend.label}: "
                        f"{result.get('end_to_end_msgs_per_s')} msg/s loss={result.get('loss')} dup={result.get('duplicate_deliveries')}",
                        flush=True,
                    )


def cmd_semantics(env: BenchEnv, out: Path, repeats: int) -> None:
    for rep in range(repeats):
        for backend in env.candidates("semantics"):
            backend = rebuild(backend, env, f"{env.tag}_sem_{rep}")
            result = guarded(env, backend, lambda b=backend: run_semantics(b))
            write_record(
                out, "semantics", {"scenario": "semantics", "backend": backend.label, "repeat": rep, **result}
            )
            print(
                f"semantics rep={rep} {backend.label}: dlq={result.get('dlq_count')} redelivery={result.get('flaky_redelivery_s')}",
                flush=True,
            )
        for fifo in (False, True):
            backend = SqsQueue(f"{env.tag}_dd{int(fifo)}_{rep}")
            result = guarded(env, backend, lambda b=backend, f=fifo: run_dedupe(b, fifo=f))
            write_record(
                out,
                "dedupe",
                {
                    "scenario": "dedupe",
                    "backend": "sqs-fifo" if fifo else "sqs-standard",
                    "repeat": rep,
                    **result,
                },
            )
        for backend in (RedisStream(f"{env.tag}_dd_{rep}"), PgOutbox(env.dbname, f"{env.tag}_dd_{rep}")):
            result = guarded(env, backend, lambda b=backend: run_dedupe(b))
            write_record(
                out, "dedupe", {"scenario": "dedupe", "backend": backend.label, "repeat": rep, **result}
            )


def cmd_config(env: BenchEnv, out: Path, repeats: int) -> None:
    for rep in range(repeats):
        sub = BenchEnv()
        sub.dbname = env.dbname
        sub.tag = f"{env.tag}c{rep}"
        result = run_config_read(sub)
        write_record(out, "config-read", {"scenario": "config-read", "repeat": rep, **result})
        print(
            f"config rep={rep}: ssm p50={result['ssm_get_parameter_ms']['p50']} pg p50={result['postgres_select_ms']['p50']} redis p50={result['redis_get_ms']['p50']} file p50={result['file_read_ms']['p50']}",
            flush=True,
        )


# ---------------------------------------------------------------------------
# Kafka 확장 (ADR-0084, EXP-0110): 적체·재생 시나리오, 버려지는 컨테이너, 실행기
# ---------------------------------------------------------------------------

BENCH_REDIS_PORT = 16379
N_SCALE = 1.0  # 스모크 시험용 건수 배율 (`--n-scale`). 실측은 1.0


def scaled(n: int) -> int:
    return max(100, int(n * N_SCALE))


def run_backpressure(
    backend: Any,
    rate: int = 1000,
    size: int = 512,
    batch: int = 10,
    pre_s: float = 6.0,
    pause_s: float = 5.0,
    post_s: float = 10.0,
    consumers: int = 1,
) -> dict[str, Any]:
    """개방 루프 `rate` msg/s로 발행하는 동안 소비자를 `pause_s`초 멈췄다 재개: 적체 최대치와 따라잡는 시간."""
    total = int((pre_s + pause_s + post_s) * rate)
    items = [(eid := str(uuid.uuid4()), make_body(i, eid, size)) for i in range(total)]
    backend.setup()
    tally = Tally()
    stop = threading.Event()
    pause = threading.Event()
    send_start = [0] * total
    cons = [
        threading.Thread(
            target=consumer_loop, args=(backend, tally, stop, batch, 1.0, pause), name=f"bench-c{i}"
        )
        for i in range(consumers)
    ]
    for t in cons:
        t.start()
    if hasattr(backend, "wait_ready"):
        backend.wait_ready(consumers)
    else:
        time.sleep(0.3)
    samples: list[
        tuple[float, int, int]
    ] = []  # (시각, 하네스 관측 적체 = 발행 확인 − 소비 확인, 브로커 보고 적체)
    sent_n = [0]
    sampler_stop = threading.Event()
    marks: dict[str, float] = {}

    def sample_depth() -> None:
        while not sampler_stop.is_set():
            try:
                d = backend.depth()
                observed = sent_n[0] - len(tally.unique)
                samples.append((time.perf_counter(), observed, d["visible"] + d["in_flight"]))
            except Exception as error:  # 표본 실패는 건너뜀
                print(f"depth sample warning: {error}", file=sys.stderr)
            sampler_stop.wait(0.25)

    sampler = threading.Thread(target=sample_depth, daemon=True)
    sampler.start()
    t0 = time.perf_counter()
    pause_at, resume_at = t0 + pre_s, t0 + pre_s + pause_s
    interval = batch / rate
    pacing_lag: list[int] = []
    errors: list[str] = []
    paused = resumed = False
    for b in range(total // batch):
        target = t0 + b * interval
        while True:
            remaining = target - time.perf_counter()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 0.002))
        now = time.perf_counter()
        if not paused and now >= pause_at:
            pause.set()
            paused = True
            marks["pause"] = now
        if paused and not resumed and now >= resume_at:
            pause.clear()
            resumed = True
            marks["resume"] = now
        pacing_lag.append(int((now - target) * 1e9))
        chunk = list(range(b * batch, (b + 1) * batch))
        t_send = now_ns()
        for seq in chunk:
            send_start[seq] = t_send
        try:
            backend.send([items[s] for s in chunk])
            sent_n[0] += len(chunk)
        except Exception as error:
            errors.append(f"produce: {type(error).__name__}: {error}")
    t_produced = time.perf_counter()
    if not resumed:
        pause.clear()
        marks["resume"] = time.perf_counter()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        with tally.lock:
            if len(tally.unique) >= total:
                break
        time.sleep(0.02)
    t_drained = time.perf_counter()
    sampler_stop.set()
    sampler.join(timeout=5)
    stop.set()
    for t in cons:
        t.join(timeout=8)
    resume_t = marks.get("resume", resume_at)
    pause_t = marks.get("pause", pause_at)
    series = [(round(ts - t0, 2), observed, broker) for ts, observed, broker in samples]
    threshold = max(2 * batch, int(0.05 * rate))
    caught_up = next(
        (ts - resume_t for ts, observed, _b in samples if ts >= resume_t and observed <= threshold), None
    )
    # send_start는 perf_counter_ns 기준이라 pause 구간 판정은 상대 시각으로 한다
    base_ns = int(t0 * 1e9)
    in_pause = [
        tally.recv_ns[s] - send_start[s]
        for s in range(total)
        if s in tally.recv_ns and (pause_t - t0) * 1e9 <= send_start[s] - base_ns < (resume_t - t0) * 1e9
    ]
    before = [
        tally.recv_ns[s] - send_start[s]
        for s in range(total)
        if s in tally.recv_ns and send_start[s] - base_ns < (pause_t - t0) * 1e9
    ]
    after = [
        tally.recv_ns[s] - send_start[s]
        for s in range(total)
        if s in tally.recv_ns and send_start[s] - base_ns >= (resume_t - t0 + 3) * 1e9
    ]
    return {
        "rate_per_s": rate,
        "size": size,
        "batch": batch,
        "consumers": consumers,
        "pre_s": pre_s,
        "pause_s": pause_s,
        "total": total,
        "unique_acked": len(tally.unique),
        "loss": total - len(tally.unique),
        "duplicate_deliveries": tally.deliveries - len(tally.unique),
        "max_backlog": max((o for _, o, _b in series), default=None),
        "backlog_at_resume": next((o for ts, o, _b in series if ts >= resume_t - t0), None),
        "broker_reported_max_backlog": max((b for _, _o, b in series), default=None),
        "broker_reported_backlog_at_end": series[-1][2] if series else None,
        "caught_up_s_after_resume": round(caught_up, 2) if caught_up is not None else None,
        "catchup_threshold_msgs": threshold,
        "drain_end_s_after_resume": round(t_drained - resume_t, 2),
        "produce_elapsed_s": round(t_produced - t0, 2),
        "publish_to_receive_before_pause_ms": dist_ms(before),
        "publish_to_receive_published_during_pause_ms": dist_ms(in_pause),
        "publish_to_receive_after_catchup_ms": dist_ms(after),
        "pacing_lag_ms": dist_ms(pacing_lag),
        "backlog_series_t_observed_broker": series,
        "errors": len(errors) + len(tally.errors),
        "error_sample": (errors + tally.errors)[:2],
    }


class RedisReplayView(RedisStream):
    """보존된 스트림을 새 consumer group(시작 ID `0`)으로 다시 읽는 보기. 정리 시 스트림은 지우지 않는다."""

    def __init__(self, source: RedisStream, group: str) -> None:
        super().__init__("view", retain=True)
        self.key = source.key
        self.dlq_key = source.dlq_key
        self.group = group
        self.label = source.label
        self.client.xgroup_create(self.key, self.group, id="0")

    def teardown(self) -> None:
        self.client.close()


class PgReplayView:
    """보존된 outbox 행(state=2)을 id 순서로 읽는 단일 소비자 보기 (SQL 재조회)."""

    def __init__(self, source: PgOutbox) -> None:
        self.table = source.table
        self.label = source.label
        self.last = 0
        self.conn = psycopg.connect(source._dsn(), autocommit=True)

    def receive(self, max_n: int, wait_s: float) -> list[Delivery]:
        rows = self.conn.execute(
            f"SELECT id, body FROM {self.table} WHERE state = 2 AND id > %s ORDER BY id LIMIT %s",
            (self.last, max_n),
        ).fetchall()
        if not rows:
            time.sleep(min(wait_s, 0.05))
            return []
        self.last = rows[-1][0]
        return [Delivery(r[0], r[1]) for r in rows]

    def ack(self, deliveries: list[Delivery]) -> None:
        return None

    def teardown(self) -> None:
        self.conn.close()


def replay_view(backend: Any, consumers: int) -> Any:
    group = f"{PREFIX}replay_{uuid.uuid4().hex[:6]}_{consumers}"
    if isinstance(backend, KafkaTopic):
        return backend.with_group(group)
    if isinstance(backend, RedisStream):
        return RedisReplayView(backend, group)
    if isinstance(backend, PgOutbox):
        return PgReplayView(backend)
    raise TypeError(f"replay unsupported: {type(backend).__name__}")


def run_replay(
    backend: Any, n: int, size: int, consumer_counts: list[int], batch: int = 100
) -> dict[str, Any]:
    """n건을 발행·소비·확인(첫 그룹)한 뒤, 보존된 전체를 새 소비자 그룹이 처음부터 다시 읽는 데 걸리는 시간."""
    first = run_burst(backend, n, size, producers=4, consumers=4, batch=batch)
    replays = []
    for count in consumer_counts:
        view = replay_view(backend, count)
        tally = Tally()
        stop = threading.Event()
        threads = [
            threading.Thread(target=consumer_loop, args=(view, tally, stop, batch, 1.0), name=f"bench-c{i}")
            for i in range(count)
        ]
        t0 = now_ns()
        for t in threads:
            t.start()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            with tally.lock:
                if len(tally.unique) >= n:
                    break
            time.sleep(0.01)
        t_end = tally.last_ack_ns or now_ns()
        stop.set()
        for t in threads:
            t.join(timeout=8)
        first_recv = min(tally.recv_ns.values()) if tally.recv_ns else None
        unique = len(tally.unique)
        replays.append(
            {
                "consumers": count,
                "elapsed_s": round((t_end - t0) / 1e9, 3),
                "time_to_first_message_s": round((first_recv - t0) / 1e9, 3) if first_recv else None,
                "msgs_per_s": round(unique / ((t_end - t0) / 1e9), 1),
                "unique": unique,
                "loss": n - unique,
                "duplicate_deliveries": tally.deliveries - unique,
                "errors": len(tally.errors),
                "error_sample": tally.errors[:2],
            }
        )
        view.teardown()
    return {
        "n": n,
        "size": size,
        "first_pass": {
            k: first.get(k)
            for k in ("end_to_end_msgs_per_s", "elapsed_s", "loss", "duplicate_deliveries", "unique_acked")
        },
        "replays": replays,
    }


DOCKER_RUN_COMMON = ["docker", "run", "-d", "--rm", "-m", "1g"]


class BenchContainers:
    """버려지는 비교 대상 컨테이너. 이름 접두사 `bench-`, `--rm`, 종료 시 강제 제거 (저장소 Compose와 무관)."""

    SPECS: dict[str, list[str]] = {
        "bench-kafka": [
            *DOCKER_RUN_COMMON,
            "--name",
            "bench-kafka",
            "-p",
            "127.0.0.1:19092:9092",
            "-e",
            "KAFKA_NODE_ID=1",
            "-e",
            "KAFKA_PROCESS_ROLES=broker,controller",
            "-e",
            "KAFKA_LISTENERS=PLAINTEXT://:9092,CONTROLLER://:9093",
            "-e",
            "KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://127.0.0.1:19092",
            "-e",
            "KAFKA_CONTROLLER_LISTENER_NAMES=CONTROLLER",
            "-e",
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT",
            "-e",
            "KAFKA_CONTROLLER_QUORUM_VOTERS=1@localhost:9093",
            "-e",
            "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1",
            "-e",
            "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1",
            "-e",
            "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR=1",
            "-e",
            "KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS=0",
            "-e",
            "KAFKA_HEAP_OPTS=-Xms512m -Xmx512m",
            "apache/kafka:4.1.0",
        ],
        "bench-redpanda": [
            *DOCKER_RUN_COMMON,
            "--name",
            "bench-redpanda",
            "-p",
            "127.0.0.1:19094:19094",
            "docker.redpanda.com/redpandadata/redpanda:v25.2.10",
            "redpanda",
            "start",
            "--smp",
            "1",
            "--memory",
            "512M",
            "--reserve-memory",
            "0M",
            "--overprovisioned",
            "--node-id",
            "0",
            "--check=false",
            "--kafka-addr",
            "PLAINTEXT://0.0.0.0:19094",
            "--advertise-kafka-addr",
            "PLAINTEXT://127.0.0.1:19094",
        ],
        "bench-redis": [
            *DOCKER_RUN_COMMON,
            "--name",
            "bench-redis",
            "-p",
            f"127.0.0.1:{BENCH_REDIS_PORT}:6379",
            "redis:7.4-alpine",
            "redis-server",
            "--appendonly",
            "yes",
        ],
    }

    def __init__(self, names: list[str]) -> None:
        self.names = names

    @staticmethod
    def remove(names: list[str]) -> None:
        for name in names:
            if not name.startswith("bench-"):
                raise ValueError(f"refusing to remove non-bench container: {name}")
        subprocess.run(["docker", "rm", "-f", *names], capture_output=True, text=True, timeout=60)

    def __enter__(self) -> BenchContainers:
        try:
            self.remove(self.names)
            for name in self.names:
                result = subprocess.run(self.SPECS[name], capture_output=True, text=True, timeout=120)
                if result.returncode != 0:
                    raise RuntimeError(f"docker run {name}: {result.stderr.strip()}")
                print(f"started {name}: {result.stdout.strip()[:12]}", flush=True)
            for name in self.names:
                self.wait_ready(name)
        except BaseException:
            self.remove(self.names)
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self.remove(self.names)
        left = subprocess.run(
            ["docker", "ps", "-a", "--filter", "name=bench-", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
        ).stdout.split()
        print(f"bench containers remaining after cleanup: {left}", flush=True)

    @staticmethod
    def wait_ready(name: str, timeout: float = 120.0) -> None:
        deadline = time.monotonic() + timeout
        last = ""
        while time.monotonic() < deadline:
            try:
                if name == "bench-redis":
                    redis.Redis(host="127.0.0.1", port=BENCH_REDIS_PORT).ping()
                    return
                bootstrap = KAFKA_BOOTSTRAP if name == "bench-kafka" else REDPANDA_BOOTSTRAP
                admin = AdminClient({"log_level": 3, "bootstrap.servers": bootstrap})
                meta = admin.list_topics(timeout=3)
                if meta.brokers:
                    print(f"ready {name} (brokers={len(meta.brokers)})", flush=True)
                    return
            except Exception as error:
                last = str(error)
            time.sleep(1)
        logs = subprocess.run(["docker", "logs", "--tail", "20", name], capture_output=True, text=True)
        raise RuntimeError(f"{name} not ready in {timeout}s: {last}\n{logs.stdout}{logs.stderr}")


def container_for(backend: Any) -> list[str]:
    if isinstance(backend, SqsQueue):
        return ["aiops-floci-1"]
    if isinstance(backend, (RedisStream, RedisReplayView)):
        return ["bench-redis"]
    if isinstance(backend, PgOutbox):
        return ["aiops-postgres-1"]
    if isinstance(backend, KafkaTopic):
        return ["bench-redpanda" if backend.flavor == "redpanda" else "bench-kafka"]
    return []


def container_memory_mib(name: str) -> float | None:
    try:
        out = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name],
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.split()
        return round(parse_mib(out[0]), 1)
    except (subprocess.SubprocessError, ValueError, IndexError):
        return None


def cgroup_peak_bytes(name: str) -> int | None:
    """컨테이너 cgroup v2 `memory.peak`: 컨테이너 시작 이후 최대 메모리(페이지 캐시 포함). 누적 최댓값."""
    try:
        out = subprocess.run(
            ["docker", "exec", name, "sh", "-c", "cat /sys/fs/cgroup/memory.peak"],
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip()
        return int(out)
    except (subprocess.SubprocessError, ValueError):
        return None


SHARED_LIMIT_MIB = {"aiops-floci-1": 768.0, "aiops-postgres-1": 768.0}


def shared_headroom_ok(backend: Any) -> str | None:
    """공유 스택 보호: Floci·PostgreSQL이 한도의 75%를 넘은 상태면 큰 시험을 건너뛴다. 건너뛴 사유 반환."""
    for name in container_for(backend):
        limit = SHARED_LIMIT_MIB.get(name)
        if limit is None:
            continue
        used = container_memory_mib(name)
        if used is not None and used > 0.75 * limit:
            return f"skipped: {name} memory {used} MiB > 75% of {limit} MiB limit"
    return None


def kafka_environment_snapshot(containers: list[str]) -> dict[str, Any]:
    import confluent_kafka

    def sh(cmd: list[str]) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
        except (subprocess.SubprocessError, OSError) as error:
            return f"unavailable: {error}"

    snap: dict[str, Any] = {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "confluent_kafka": confluent_kafka.version(),
        "librdkafka": confluent_kafka.libversion(),
        "boto3": boto3.__version__,
        "psycopg": psycopg.__version__,
        "redis_py": redis.__version__,
        "uptime": sh(["uptime"]),
        "docker_server_memory": sh(["docker", "info", "--format", "{{.MemTotal}} bytes, {{.NCPU}} CPUs"]),
        "floci_image": sh(["docker", "inspect", "-f", "{{.Config.Image}}", "aiops-floci-1"]),
        "postgres_image": sh(["docker", "inspect", "-f", "{{.Config.Image}}", "aiops-postgres-1"]),
        "postgres_synchronous_commit": sh(
            [
                "docker",
                "exec",
                "aiops-postgres-1",
                "psql",
                "-U",
                "postgres",
                "-Atc",
                "show synchronous_commit",
            ]
        ),
        "docker_stats_shared_before": sh(
            [
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}",
                "aiops-floci-1",
                "aiops-postgres-1",
            ]
        ),
    }
    for name in containers:
        snap[f"{name}_image"] = sh(["docker", "inspect", "-f", "{{.Config.Image}}", name])
        snap[f"{name}_memory_limit_bytes"] = sh(["docker", "inspect", "-f", "{{.HostConfig.Memory}}", name])
        snap[f"{name}_idle_stats"] = sh(
            ["docker", "stats", "--no-stream", "--format", "cpu={{.CPUPerc}} mem={{.MemUsage}}", name]
        )
    if "bench-redis" in containers:
        for key in ("appendonly", "appendfsync"):
            snap[f"bench_redis_{key}"] = sh(
                ["docker", "exec", "bench-redis", "redis-cli", "config", "get", key]
            )
    if "bench-kafka" in containers:
        snap["bench_kafka_server_properties"] = sh(
            [
                "docker",
                "exec",
                "bench-kafka",
                "sh",
                "-c",
                "grep -E '^(log.flush|num.partitions|num.io.threads|num.network.threads|log.retention|group.initial|min.insync|default.replication|offsets.topic.replication)' /opt/kafka/config/server.properties || true",
            ]
        )
        snap["bench_kafka_effective_env"] = sh(
            ["docker", "exec", "bench-kafka", "sh", "-c", "env | grep -E '^KAFKA_' | sort"]
        )
    if "bench-redpanda" in containers:
        snap["bench_redpanda_version"] = sh(["docker", "exec", "bench-redpanda", "rpk", "version"])
    return snap


def backends_for(
    env: BenchEnv, tag: str, redpanda: bool, acks1: bool = True, async_commit: bool = False
) -> list[Any]:
    out: list[Any] = [
        SqsQueue(tag),
        RedisStream(tag),
        PgOutbox(env.dbname, tag, poll_ms=20),
        KafkaTopic(tag, "kafka", "all"),
    ]
    if acks1:
        out.append(KafkaTopic(tag, "kafka", "1"))
    if async_commit:
        out.append(KafkaTopic(tag, "kafka", "all", commit="async"))
    if redpanda:
        out.append(KafkaTopic(tag, "redpanda", "all"))
    return out


def run_cell(
    env: BenchEnv,
    out: Path,
    scenario: str,
    phase: str,
    backend: Any,
    tag: str,
    rep: int,
    sample: bool,
    fn: Any,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """한 후보로 한 시험을 실행하고 원시 레코드를 쓴다. 새 이름 객체 + 실패는 `fatal`로 기록."""
    backend = rebuild(backend, env, tag)
    skip = shared_headroom_ok(backend) if phase in {"big"} else None
    if skip:
        record = {
            "scenario": scenario,
            "phase": phase,
            "backend": backend.label,
            "repeat": rep,
            "skipped": skip,
            **(extra or {}),
        }
        write_record(out, scenario, record)
        print(f"{scenario}/{phase} {backend.label}: {skip}", flush=True)
        return record
    with DockerSampler(sample, container_for(backend)) as sampler:
        result = guarded(env, backend, lambda b=backend: fn(b))
    record = {
        "scenario": scenario,
        "phase": phase,
        "backend": backend.label,
        "repeat": rep,
        "peak_cpu_percent": dict(sampler.peak),
        "peak_mem_mib": {k: round(v, 1) for k, v in sampler.peak_mem_mib.items()},
        **(extra or {}),
        **result,
    }
    write_record(out, scenario, record)
    return record


def cmd_kafka(env: BenchEnv, out: Path, repeats: int, phases: set[str], redpanda: bool, sample: bool) -> None:
    def line(r: dict[str, Any], what: str) -> None:
        print(
            f"{what} {r['backend']} rep={r['repeat']}: "
            f"e2e={r.get('end_to_end_msgs_per_s')} produce={r.get('produce_msgs_per_s')} "
            f"loss={r.get('loss')} dup={r.get('duplicate_deliveries')} err={r.get('errors')} {r.get('fatal', '')}",
            flush=True,
        )

    if "latency" in phases:
        lat_cells = ((512, 50.0),) if "lite" in phases else ((512, 50.0), (4096, 50.0), (512, 200.0))
        for size, rate in lat_cells:
            for rep in range(repeats):
                cands = backends_for(env, env.tag, redpanda) + [PgOutbox(env.dbname, env.tag, notify=True)]
                for backend in cands:
                    tag = f"{env.tag}_lat{size}_{int(rate)}_{rep}_{backend.label.replace('-', '')}"
                    r = run_cell(
                        env,
                        out,
                        "kafka-latency",
                        "latency",
                        backend,
                        tag,
                        rep,
                        False,
                        lambda b, sz=size, rt=rate: run_paced(b, scaled(400), rt, sz),
                        {"size": size, "rate_per_s": rate},
                    )
                    p = r.get("publish_to_receive_ms") or {}
                    print(
                        f"latency size={size} rate={rate} rep={rep} {r['backend']}: recv p50={p.get('p50')} "
                        f"p95={p.get('p95')} p99={p.get('p99')} loss={r.get('loss')} {r.get('fatal', '')}",
                        flush=True,
                    )

    def throughput(
        phase: str, n: int, size: int, cells: list[tuple[int, int, int]], backends_fn: Any
    ) -> None:
        for producers, consumers, batch in cells:
            for rep in range(repeats):
                for backend in backends_fn(batch):
                    tag = f"{env.tag}_{phase}{size}_{producers}{consumers}{batch}_{rep}_{backend.label.replace('-', '')}"
                    r = run_cell(
                        env,
                        out,
                        "kafka-throughput",
                        phase,
                        backend,
                        tag,
                        rep,
                        sample,
                        lambda b, sz=size, p=producers, c=consumers, bt=batch: run_burst(b, n, sz, p, c, bt),
                        {"size_req": size},
                    )
                    print(f"throughput[{phase}] n={n} size={size} P{producers}C{consumers}b{batch}", end=" ")
                    line(r, "")

    def standard(batch: int) -> list[Any]:
        cands = backends_for(env, env.tag, redpanda, async_commit=True)
        return [c for c in cands if not (isinstance(c, SqsQueue) and batch > 10)]

    def lite_set(batch: int) -> list[Any]:
        cands = backends_for(env, env.tag, redpanda)
        return [c for c in cands if not (isinstance(c, SqsQueue) and batch > 10)]

    if "lite" in phases:  # 시간 제한 축소 격자: 512 B, 2,000·20,000건, 생산자 1/4 × 소비자 1/4, 배치 10
        throughput("compat", scaled(2000), 512, [(1, 1, 10), (4, 1, 10), (4, 4, 10)], lite_set)
        throughput("ladder", scaled(20000), 512, [(1, 1, 10), (4, 4, 10)], lite_set)
    if "compat" in phases:  # EXP-0105와 같은 격자 (2,000건)
        for size in (512, 4096):
            throughput("compat", scaled(2000), size, [(1, 1, 1), (1, 1, 10), (4, 4, 1), (4, 4, 10)], standard)
    if "ladder" in phases:  # 20,000건, 생산자 1/4/16 × 소비자 1/4
        throughput(
            "ladder",
            20000,
            512,
            [(1, 1, 10), (4, 1, 10), (4, 4, 10), (16, 1, 10), (16, 4, 10), (16, 4, 100)],
            standard,
        )
        throughput("ladder", scaled(20000), 4096, [(4, 4, 10), (16, 4, 10), (16, 4, 100)], standard)
    if "big" in phases:  # 100,000건. 공유 스택 후보는 512 B만
        throughput("big", scaled(100000), 512, [(16, 4, 10), (16, 4, 100)], standard)

        def kafka_only(_batch: int) -> list[Any]:
            cands: list[Any] = [KafkaTopic(env.tag, "kafka", "all"), KafkaTopic(env.tag, "kafka", "1")]
            cands.append(KafkaTopic(env.tag, "kafka", "all", commit="async"))
            if redpanda:
                cands.append(KafkaTopic(env.tag, "redpanda", "all"))
            return cands

        throughput("big", scaled(100000), 4096, [(16, 4, 100)], kafka_only)
        throughput(
            "big",
            100000,
            512,
            [(16, 4, 100)],
            lambda b: [KafkaTopic(env.tag, "kafka", "all", commit="async")],
        )
    if "backpressure" in phases:
        for rep in range(repeats):
            cands = backends_for(env, env.tag, redpanda, acks1=False)
            cands.append(KafkaTopic(env.tag, "kafka", "all", commit="async"))
            for backend in cands:
                tag = f"{env.tag}_bp{rep}_{backend.label.replace('-', '')}"
                bp = (
                    (lambda b: run_backpressure(b, pre_s=3.0, pause_s=3.0, post_s=6.0))
                    if "lite" in phases
                    else run_backpressure
                )
                r = run_cell(env, out, "kafka-backpressure", "backpressure", backend, tag, rep, False, bp)
                print(
                    f"backpressure rep={rep} {r['backend']}: max_backlog={r.get('max_backlog')} "
                    f"caught_up_s={r.get('caught_up_s_after_resume')} loss={r.get('loss')} dup={r.get('duplicate_deliveries')} {r.get('fatal', '')}",
                    flush=True,
                )
    if "ordering" in phases:
        for rep in range(repeats):
            for backend in backends_for(env, env.tag, redpanda, acks1=False):
                tag = f"{env.tag}_ord{rep}_{backend.label.replace('-', '')}"
                r = run_cell(
                    env,
                    out,
                    "kafka-ordering",
                    "ordering",
                    backend,
                    tag,
                    rep,
                    False,
                    lambda b: run_burst(b, scaled(20000), 512, 1, 4, 10, keys=16),
                )
                print(
                    f"ordering rep={rep} {r['backend']}: key_inversions={r.get('key_order_inversions')} "
                    f"global_inversions={r.get('order_inversions')} loss={r.get('loss')} {r.get('fatal', '')}",
                    flush=True,
                )
    if "replay" in phases:
        for rep in range(repeats):
            cands: list[Any] = [
                KafkaTopic(env.tag, "kafka", "all"),
                RedisStream(env.tag, retain=True),
                PgOutbox(env.dbname, env.tag, poll_ms=20, retain=True),
            ]
            if redpanda:
                cands.insert(1, KafkaTopic(env.tag, "redpanda", "all"))
            for backend in cands:
                tag = f"{env.tag}_rp{rep}_{backend.label.replace('-', '')}"
                counts = [1] if isinstance(backend, PgOutbox) else [1, 4]
                r = run_cell(
                    env,
                    out,
                    "kafka-replay",
                    "replay",
                    backend,
                    tag,
                    rep,
                    False,
                    lambda b, cs=counts: run_replay(
                        b, scaled(20000 if "lite" in phases else 100000), 512, cs
                    ),
                )
                print(
                    f"replay rep={rep} {r['backend']}: {[(x['consumers'], x['elapsed_s'], x['unique']) for x in r.get('replays', [])]} {r.get('fatal', '')}",
                    flush=True,
                )
    if "dedupe" in phases:
        for rep in range(repeats):
            cands = [KafkaTopic(env.tag, "kafka", "all")] + (
                [KafkaTopic(env.tag, "redpanda", "all")] if redpanda else []
            )
            for backend in cands:
                tag = f"{env.tag}_dd{rep}_{backend.label.replace('-', '')}"
                r = run_cell(env, out, "kafka-dedupe", "dedupe", backend, tag, rep, False, run_dedupe)
                print(
                    f"dedupe rep={rep} {r['backend']}: delivered={r.get('delivered_total')} twice={r.get('event_ids_delivered_twice')} {r.get('fatal', '')}",
                    flush=True,
                )
    if "perf" in phases:
        cmd_kafka_jvm_perf(out)
    peaks = {
        name: cgroup_peak_bytes(name)
        for name in ("bench-kafka", "bench-redpanda", "bench-redis")
        if name in container_names_running()
    }
    write_record(
        out,
        "kafka-memory",
        {
            "scenario": "kafka-memory",
            "cgroup_memory_peak_bytes": peaks,
            "idle_after_run_mib": {n: container_memory_mib(n) for n in peaks},
        },
    )


def container_names_running() -> list[str]:
    return subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True
    ).stdout.split()


def cmd_kafka_jvm_perf(out: Path) -> None:
    """Kafka 배포본의 JVM 성능 시험 도구(Python GIL 없는 상한). 호스트 네트워크 별도 컨테이너 `bench-kafka-perf`."""
    topic = f"{PREFIX}perf_{uuid.uuid4().hex[:6]}"
    admin = AdminClient({"log_level": 3, "bootstrap.servers": KAFKA_BOOTSTRAP})
    for future in admin.create_topics([NewTopic(topic, num_partitions=4, replication_factor=1)]).values():
        future.result(30)

    def run(tool: str, args: list[str], timeout: int = 600) -> dict[str, Any]:
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            "bench-kafka-perf",
            "-m",
            "512m",
            "--network",
            "host",
            "-e",
            "KAFKA_HEAP_OPTS=-Xms256m -Xmx256m",
            "apache/kafka:4.1.0",
            f"/opt/kafka/bin/{tool}",
            *args,
        ]
        t0 = time.monotonic()
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            lines = (res.stdout + res.stderr).strip().splitlines()
            return {
                "tool": tool,
                "args": args,
                "exit": res.returncode,
                "elapsed_s": round(time.monotonic() - t0, 1),
                "tail": lines[-6:],
            }
        finally:
            BenchContainers.remove(["bench-kafka-perf"])

    bootstrap = KAFKA_BOOTSTRAP
    try:
        for acks in ("all", "1"):
            for size in (512, 4096):
                r = run(
                    "kafka-producer-perf-test.sh",
                    [
                        "--topic",
                        topic,
                        "--num-records",
                        str(scaled(1_000_000 if size == 512 else 300_000)),
                        "--record-size",
                        str(size),
                        "--throughput",
                        "-1",
                        "--producer-props",
                        f"bootstrap.servers={bootstrap}",
                        f"acks={acks}",
                        "linger.ms=5",
                        "batch.size=65536",
                    ],
                )
                write_record(
                    out,
                    "kafka-jvm-perf",
                    {"scenario": "kafka-jvm-perf", "kind": "producer", "acks": acks, "size": size, **r},
                )
                print(
                    f"jvm producer acks={acks} size={size}: {r['tail'][-1] if r['tail'] else r}", flush=True
                )
        r = run(
            "kafka-consumer-perf-test.sh",
            [
                "--bootstrap-server",
                bootstrap,
                "--topic",
                topic,
                "--group",
                f"{PREFIX}perf_group",
                "--messages",
                str(scaled(1_000_000)),
                "--timeout",
                "60000",
            ],
        )
        write_record(out, "kafka-jvm-perf", {"scenario": "kafka-jvm-perf", "kind": "consumer", **r})
        print(f"jvm consumer: {r['tail'][-1] if r['tail'] else r}", flush=True)
    finally:
        try:
            for future in admin.delete_topics([topic], operation_timeout=30).values():
                future.result(30)
        except Exception as error:
            print(f"cleanup warning: delete perf topic: {error}", file=sys.stderr)


def cmd_kafka_cleanup_topics() -> None:
    """남은 `bench_` 토픽·그룹 삭제 (브로커가 떠 있을 때)."""
    for bootstrap in (KAFKA_BOOTSTRAP, REDPANDA_BOOTSTRAP):
        try:
            admin = AdminClient({"log_level": 3, "bootstrap.servers": bootstrap})
            topics = [t for t in admin.list_topics(timeout=3).topics if t.startswith(PREFIX)]
            for topic in topics:
                admin.delete_topics([topic], operation_timeout=30)[topic].result(30)
                print("deleted topic", bootstrap, topic)
        except Exception as error:
            print(f"kafka cleanup skipped for {bootstrap}: {error}")


def cmd_cleanup() -> None:
    """접두사 `bench_` 잔여물만 정리 (큐, Redis 키, SSM 파라미터, 임시 DB, Kafka 토픽, `bench-` 컨테이너)."""
    cmd_kafka_cleanup_topics()
    BenchContainers.remove(["bench-kafka", "bench-redpanda", "bench-redis", "bench-kafka-perf"])
    print("removed bench-* containers (if any)")
    sqs = boto3.client(
        "sqs",
        endpoint_url=AWS_ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    for url in sqs.list_queues(QueueNamePrefix=PREFIX).get("QueueUrls", []):
        sqs.delete_queue(QueueUrl=url)
        print("deleted queue", url)
    rds = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    for key in rds.scan_iter(match=f"{PREFIX}*"):
        rds.delete(key)
        print("deleted redis key", key)
    ssm = boto3.client(
        "ssm",
        endpoint_url=AWS_ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    names = [
        p["Name"]
        for p in ssm.get_parameters_by_path(Path=f"/{PREFIX}cfg", Recursive=True).get("Parameters", [])
    ]
    for start in range(0, len(names), 10):
        ssm.delete_parameters(Names=names[start : start + 10])
        print("deleted ssm", names[start : start + 10])
    with psycopg.connect(PG_ADMIN_DSN, autocommit=True) as admin:
        for (db,) in admin.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE %s", (f"{PREFIX}%",)
        ).fetchall():
            admin.execute(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)')
            print("dropped database", db)


# ---------------------------------------------------------------------------
# 요약 (원시 JSONL → 마크다운 표)
# ---------------------------------------------------------------------------


def load(out: Path, scenario: str) -> list[dict[str, Any]]:
    path = out / f"raw-{scenario}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def med_range(values: list[float]) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "-"
    return f"{statistics.median(values):.1f} [{min(values):.1f}–{max(values):.1f}]"


def cmd_summary(out: Path) -> None:
    rows = load(out, "latency")
    print("### latency (publish→receive / publish→ack, ms; median of repeats [min–max])\n")
    print("| size | backend | reps | send call p50 | recv p50 | recv p95 | ack p95 | loss | dup |")
    print("|---|---|---|---|---|---|---|---|---|")
    group: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if "fatal" not in r:
            group[(r["size"], r["backend"])].append(r)
    for (size, backend), rs in sorted(group.items()):
        print(
            f"| {size} | {backend} | {len(rs)} | {med_range([r['send_call_ms']['p50'] for r in rs])} | "
            f"{med_range([r['publish_to_receive_ms']['p50'] for r in rs])} | {med_range([r['publish_to_receive_ms']['p95'] for r in rs])} | "
            f"{med_range([r['publish_to_ack_ms']['p95'] for r in rs])} | {sum(r['loss'] for r in rs)} | {sum(r['duplicate_deliveries'] for r in rs)} |"
        )
    rows = load(out, "throughput")
    print("\n### throughput (end-to-end msg/s; median [min–max])\n")
    print(
        "| size | P/C/batch | backend | reps | e2e msg/s | produce msg/s | send call p95 ms | loss | dup | errors |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    group2: dict[tuple[int, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if "fatal" not in r:
            group2[(r["size"], f"{r['producers']}/{r['consumers']}/{r['batch']}", r["backend"])].append(r)
    for (size, cfg, backend), rs in sorted(group2.items()):
        print(
            f"| {size} | {cfg} | {backend} | {len(rs)} | {med_range([r['end_to_end_msgs_per_s'] for r in rs])} | "
            f"{med_range([r['produce_msgs_per_s'] for r in rs])} | {med_range([r['send_call_ms']['p95'] for r in rs])} | "
            f"{sum(r['loss'] for r in rs)} | {sum(r['duplicate_deliveries'] for r in rs)} | {sum(r['errors'] for r in rs)} |"
        )
    fatal = [
        r
        for s in ("latency", "throughput", "semantics", "dedupe", "config-read")
        for r in load(out, s)
        if "fatal" in r
    ]
    if fatal:
        print(f"\nfatal records: {len(fatal)} (e.g. {fatal[0]['fatal']})")
    rows = load(out, "semantics")
    print("\n### semantics (visibility 2s, maxReceive 3; 60 ok + 20 flaky + 5 poison)\n")
    print(
        "| backend | reps | flaky redelivery s median | poison deliveries each | monotonic receive count | time to DLQ s | dlq | redrive moved | redrive s | depth probe p50 ms |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    group3: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if "fatal" not in r:
            group3[r["backend"]].append(r)
    for backend, rs in sorted(group3.items()):
        print(
            f"| {backend} | {len(rs)} | {med_range([r['flaky_redelivery_s']['median'] for r in rs])} | "
            f"{sorted({tuple(r['poison_deliveries_each']) for r in rs})} | {all(r['poison_receive_count_monotonic'] for r in rs)} | "
            f"{med_range([r['time_to_dlq_s_since_first_poison_delivery'] for r in rs])} | {[r['dlq_count'] for r in rs]} | "
            f"{[r['redrive_moved'] for r in rs]} | {med_range([r['redrive_s'] for r in rs])} | {med_range([r['depth_probe_ms']['p50'] for r in rs])} |"
        )
    rows = load(out, "dedupe")
    print("\n### duplicate publish (100 events published twice)\n")
    print("| backend | reps | accepted | delivered total | distinct | delivered twice |")
    print("|---|---|---|---|---|---|")
    group4: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if "fatal" not in r:
            group4[r["backend"]].append(r)
    for backend, rs in sorted(group4.items()):
        print(
            f"| {backend} | {len(rs)} | {[r['accepted_rows_or_calls'] for r in rs]} | {[r['delivered_total'] for r in rs]} | "
            f"{[r['distinct_event_ids'] for r in rs]} | {[r['event_ids_delivered_twice'] for r in rs]} |"
        )
    rows = load(out, "config-read")
    print(
        "\n### config read (ms, 1000 sequential reads per repeat; median of per-repeat p50/p95 [min–max])\n"
    )
    print("| source | reps | p50 | p95 | p99 |")
    print("|---|---|---|---|---|")
    for key in (
        "ssm_get_parameter_ms",
        "postgres_select_ms",
        "redis_get_ms",
        "file_read_ms",
        "ssm_new_client_first_call_ms",
    ):
        rs = [r for r in rows if key in r]
        if rs:
            print(
                f"| {key} | {len(rs)} | {med_range([r[key]['p50'] for r in rs])} | {med_range([r[key]['p95'] for r in rs])} | {med_range([r[key]['p99'] for r in rs])} |"
            )
    if rows:
        print(
            "\nssm stale reads after write (of 300):", [r["ssm_read_after_write_stale_of_300"] for r in rows]
        )
        print("ssm concurrent:", [r["ssm_concurrent"] for r in rows])


def cmd_kafka_summary(out: Path) -> None:
    def ok(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if "fatal" not in r and "skipped" not in r]

    rows = ok(load(out, "kafka-latency"))
    print("### latency (publish→receive / publish→ack, ms; median of per-repeat percentiles [min–max])\n")
    print(
        "| size | rate/s | backend | reps | send p50 | recv p50 | recv p95 | recv p99 | ack p95 | loss | dup | errors |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    grp: dict[tuple[int, float, str], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grp[(r["size"], r["rate_per_s"], r["backend"])].append(r)
    for (size, rate, backend), rs in sorted(grp.items()):
        print(
            f"| {size} | {rate:g} | {backend} | {len(rs)} | {med_range([r['send_call_ms']['p50'] for r in rs])} | "
            f"{med_range([r['publish_to_receive_ms']['p50'] for r in rs])} | {med_range([r['publish_to_receive_ms']['p95'] for r in rs])} | "
            f"{med_range([r['publish_to_receive_ms']['p99'] for r in rs])} | {med_range([r['publish_to_ack_ms']['p95'] for r in rs])} | "
            f"{sum(r['loss'] for r in rs)} | {sum(r['duplicate_deliveries'] for r in rs)} | {sum(r['errors'] for r in rs)} |"
        )
    allrows = load(out, "kafka-throughput")
    print(
        "\n### throughput (end-to-end msg/s; median [min–max]; mem = 후보 컨테이너 docker stats 최대 MiB, 거친 표본)\n"
    )
    print(
        "| phase | n | size | P/C/batch | backend | reps | e2e msg/s | produce msg/s | send call p95 ms | loss | dup | errors | group ready s | peak mem MiB | peak CPU % |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    g2: dict[tuple[str, int, int, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in ok(allrows):
        g2[
            (r["phase"], r["n"], r["size"], f"{r['producers']}/{r['consumers']}/{r['batch']}", r["backend"])
        ].append(r)
    for (phase, n, size, cfg, backend), rs in sorted(g2.items()):
        mem = max((max(r.get("peak_mem_mib", {}).values(), default=0) for r in rs), default=0)
        cpu = max((max(r.get("peak_cpu_percent", {}).values(), default=0) for r in rs), default=0)
        ready = [r["group_ready_s"] for r in rs if r.get("group_ready_s") is not None]
        print(
            f"| {phase} | {n} | {size} | {cfg} | {backend} | {len(rs)} | {med_range([r['end_to_end_msgs_per_s'] for r in rs])} | "
            f"{med_range([r['produce_msgs_per_s'] for r in rs])} | {med_range([r['send_call_ms']['p95'] for r in rs])} | "
            f"{sum(r['loss'] for r in rs)} | {sum(r['duplicate_deliveries'] for r in rs)} | {sum(r['errors'] for r in rs)} | "
            f"{med_range(ready) if ready else '-'} | {mem:.0f} | {cpu:.0f} |"
        )
    skipped = [r for r in allrows if "skipped" in r]
    fatal = [
        r
        for s_ in (
            "kafka-latency",
            "kafka-throughput",
            "kafka-backpressure",
            "kafka-ordering",
            "kafka-replay",
            "kafka-dedupe",
        )
        for r in load(out, s_)
        if "fatal" in r
    ]
    if skipped:
        print(f"\nskipped cells: {len(skipped)} ({skipped[0]['skipped']})")
    if fatal:
        print(f"\nfatal records: {len(fatal)} (e.g. {fatal[0]['backend']}: {fatal[0]['fatal']})")
    rows = ok(load(out, "kafka-backpressure"))
    print(
        "\n### backpressure (1,000 msg/s 발행, 소비자 1개를 정지 후 재개: 전체 격자 5 s, `lite` 3 s, raw의 `pause_s`; median [min–max])\n"
    )
    print(
        "| backend | reps | max backlog (msgs, 하네스 관측) | broker 보고 최대 lag | backlog at resume | caught up s after resume | all drained s after resume | recv p99 ms (published during pause) | recv p99 ms (after catch-up) | loss | dup | errors |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    g3: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        g3[r["backend"]].append(r)
    for backend, rs in sorted(g3.items()):
        caught = [r["caught_up_s_after_resume"] for r in rs if r["caught_up_s_after_resume"] is not None]
        print(
            f"| {backend} | {len(rs)} | {med_range([r['max_backlog'] for r in rs])} | "
            f"{med_range([r['broker_reported_max_backlog'] for r in rs])} | {med_range([r['backlog_at_resume'] for r in rs])} | "
            f"{med_range(caught) if caught else 'never'} ({len(caught)}/{len(rs)}) | "
            f"{med_range([r['drain_end_s_after_resume'] for r in rs])} | "
            f"{med_range([r['publish_to_receive_published_during_pause_ms']['p99'] for r in rs])} | "
            f"{med_range([r['publish_to_receive_after_catchup_ms']['p99'] for r in rs])} | {sum(r['loss'] for r in rs)} | "
            f"{sum(r['duplicate_deliveries'] for r in rs)} | {sum(r['errors'] for r in rs)} |"
        )
    rows = ok(load(out, "kafka-ordering"))
    print("\n### ordering (생산자 1, 소비자 4, 20,000건, 키 16개 = seq % 16)\n")
    print("| backend | reps | same-key inversions per run | global inversions per run | loss | dup |")
    print("|---|---|---|---|---|---|")
    g4: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        g4[r["backend"]].append(r)
    for backend, rs in sorted(g4.items()):
        print(
            f"| {backend} | {len(rs)} | {[r['key_order_inversions'] for r in rs]} | {[r['order_inversions'] for r in rs]} | "
            f"{sum(r['loss'] for r in rs)} | {sum(r['duplicate_deliveries'] for r in rs)} |"
        )
    rows = ok(load(out, "kafka-replay"))
    print(
        "\n### replay (n건 512 B 보존 후 새 소비자 그룹이 처음부터 재독; n은 raw의 `n`; median [min–max])\n"
    )
    print(
        "| backend | replay consumers | reps | elapsed s | msgs/s | time to first msg s | unique | loss | dup | first-pass e2e msg/s |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    g5: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        for rp in r["replays"]:
            g5[(r["backend"], rp["consumers"])].append({**rp, "first": r["first_pass"]})
    for (backend, c), rs in sorted(g5.items()):
        print(
            f"| {backend} | {c} | {len(rs)} | {med_range([x['elapsed_s'] for x in rs])} | {med_range([x['msgs_per_s'] for x in rs])} | "
            f"{med_range([x['time_to_first_message_s'] for x in rs])} | {sorted({x['unique'] for x in rs})} | {sum(x['loss'] for x in rs)} | "
            f"{sum(x['duplicate_deliveries'] for x in rs)} | {med_range([x['first']['end_to_end_msgs_per_s'] for x in rs])} |"
        )
    rows = ok(load(out, "kafka-dedupe"))
    if rows:
        print("\n### duplicate publish (100 events published twice by the application)\n")
        print("| backend | reps | accepted | delivered total | distinct | delivered twice |")
        print("|---|---|---|---|---|---|")
        g6: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            g6[r["backend"]].append(r)
        for backend, rs in sorted(g6.items()):
            print(
                f"| {backend} | {len(rs)} | {[r['accepted_rows_or_calls'] for r in rs]} | {[r['delivered_total'] for r in rs]} | "
                f"{[r['distinct_event_ids'] for r in rs]} | {[r['event_ids_delivered_twice'] for r in rs]} |"
            )
    rows = load(out, "kafka-jvm-perf")
    if rows:
        print(
            "\n### JVM perf tools (Kafka distribution, host network, separate container; last output line)\n"
        )
        for r in rows:
            print(
                f"- {r['kind']} acks={r.get('acks', '-')} size={r.get('size', '-')}: `{(r.get('tail') or ['-'])[-1]}`"
            )
    rows = load(out, "kafka-memory")
    for r in rows:
        print(
            f"\ncgroup memory.peak bytes (컨테이너 시작 이후 누적 최대, 페이지 캐시 포함): {r['cgroup_memory_peak_bytes']}; 종료 시 docker stats MiB: {r['idle_after_run_mib']}"
        )


def run_kafka_command(args: argparse.Namespace) -> None:
    global REDIS_PORT, N_SCALE
    N_SCALE = args.n_scale
    names = ["bench-kafka", "bench-redis"] + ([] if args.no_redpanda else ["bench-redpanda"])
    phases = set(args.phases.split(","))
    unknown = phases - {
        "lite",
        "latency",
        "compat",
        "ladder",
        "big",
        "backpressure",
        "ordering",
        "replay",
        "dedupe",
        "perf",
    }
    if unknown:
        raise SystemExit(f"unknown phases: {sorted(unknown)}")
    args.out.mkdir(parents=True, exist_ok=True)
    with BenchContainers(names):
        REDIS_PORT = BENCH_REDIS_PORT
        try:
            with BenchEnv() as env:
                snapshot = kafka_environment_snapshot(names)
                snapshot.update(
                    {
                        "tag": env.tag,
                        "database": env.dbname,
                        "args": {k: str(v) for k, v in vars(args).items()},
                    }
                )
                with (args.out / "env-kafka.jsonl").open("a") as handle:
                    handle.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
                try:
                    cmd_kafka(
                        env, args.out, args.repeats, phases, not args.no_redpanda, not args.no_docker_sample
                    )
                finally:
                    cmd_cleanup_own(env)
                    cmd_kafka_cleanup_topics()
        finally:
            REDIS_PORT = int(os.getenv("BENCH_REDIS_PORT", "6379"))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "command",
        choices=[
            "all",
            "latency",
            "throughput",
            "semantics",
            "config",
            "cleanup",
            "summary",
            "kafka",
            "kafka-summary",
        ],
    )
    parser.add_argument("--out", type=Path, default=Path("docs/evidence/2026-12-11/aws-review"))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument(
        "--n-latency", type=int, default=400, help="지연 시나리오 측정 건수 (워밍업 30건 별도)"
    )
    parser.add_argument("--rate", type=float, default=50.0, help="지연 시나리오 발행 속도 msg/s")
    parser.add_argument("--n-burst", type=int, default=2000, help="처리량 시나리오 메시지 건수")
    parser.add_argument("--no-docker-sample", action="store_true")
    parser.add_argument(
        "--phases",
        default="latency,compat,ladder,big,backpressure,ordering,replay,dedupe,perf",
        help="kafka 명령의 시험 단계 (쉼표 구분)",
    )
    parser.add_argument("--no-redpanda", action="store_true", help="kafka 명령에서 Redpanda 제외")
    parser.add_argument("--n-scale", type=float, default=1.0, help="kafka 명령 건수 배율 (스모크 시험용)")
    args = parser.parse_args()
    if args.command == "cleanup":
        cmd_cleanup()
        return 0
    if args.command == "summary":
        cmd_summary(args.out)
        return 0
    if args.command == "kafka-summary":
        cmd_kafka_summary(args.out)
        return 0
    if args.command == "kafka":
        run_kafka_command(args)
        return 0
    with BenchEnv() as env:
        args.out.mkdir(parents=True, exist_ok=True)
        snapshot = environment_snapshot()
        snapshot.update(
            {"tag": env.tag, "database": env.dbname, "args": {k: str(v) for k, v in vars(args).items()}}
        )
        with (args.out / "env.jsonl").open("a") as handle:
            handle.write(json.dumps(snapshot, ensure_ascii=False) + "\n")
        try:
            if args.command in {"all", "config"}:
                cmd_config(env, args.out, args.repeats)
            if args.command in {"all", "semantics"}:
                cmd_semantics(env, args.out, args.repeats)
            if args.command in {"all", "latency"}:
                cmd_latency(env, args.out, args.repeats, args.n_latency, args.rate)
            if args.command in {"all", "throughput"}:
                cmd_throughput(env, args.out, args.repeats, args.n_burst, not args.no_docker_sample)
        finally:
            cmd_cleanup_own(env)
    return 0


def cmd_cleanup_own(env: BenchEnv) -> None:
    """이 실행 태그가 만든 큐·키·SSM 파라미터만 삭제 (PG DB는 BenchEnv가 삭제)."""
    sqs = boto3.client(
        "sqs",
        endpoint_url=AWS_ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    for url in sqs.list_queues(QueueNamePrefix=PREFIX).get("QueueUrls", []):
        if env.tag in url:
            sqs.delete_queue(QueueUrl=url)
    rds = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    for key in rds.scan_iter(match=f"{PREFIX}*{env.tag}*"):
        rds.delete(key)
    rds.close()


if __name__ == "__main__":
    raise SystemExit(main())
