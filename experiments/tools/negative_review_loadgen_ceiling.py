"""EXP-0109 측정 5: 자체 열린 루프 부하 생성기의 발사 한계(`lag_ms`).

k6 도입 상향 조건(tech-adoption.md 부하 생성 L0→L1): 목표 RPS에서 `lag_ms`(예약 대비 발사 지연) p95 증가·발사 누락.
운영 스택 대신 같은 호스트의 최소 HTTP 서버(별도 프로세스)를 대상으로 해, 생성기 자체 한계만 분리한다.
송신 어댑터는 실제 httpx(연결 수 상한 없음, `CONNECTION_LIMITS`)를 쓰고 요청 본문 모양은 chat-api 메시지 송신과 같다.

사용: uv run --project experiments python experiments/tools/negative_review_loadgen_ceiling.py --out <디렉터리>
"""

import argparse
import asyncio
import json
import multiprocessing
import statistics
from pathlib import Path

import httpx

from aiops_experiments.loadgen.adapters.chat_api import CONNECTION_LIMITS
from aiops_experiments.loadgen.application.generator import LoadGenerator, SystemClock
from aiops_experiments.loadgen.domain.record import RequestRecord, SendResult
from aiops_experiments.loadgen.domain.schedule import LoadSchedule
from aiops_experiments.loadgen.domain.workload import MessageMix, MessagePayload

PORT = 18999
BODY = b'{"message_id":"x"}'
RESPONSE = (
    b"HTTP/1.1 201 Created\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n"
    % len(BODY)
) + BODY


def serve() -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                length = 0
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":")[1])
                if length:
                    await reader.readexactly(length)
                writer.write(RESPONSE)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def main() -> None:
        server = await asyncio.start_server(handle, "127.0.0.1", PORT, backlog=4096)
        async with server:
            await server.serve_forever()

    asyncio.run(main())


class HttpSender:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def send(self, payload: MessagePayload) -> SendResult:
        try:
            response = await self._client.post("/v1/conversations/c/messages", json={"content": "x" * 64})
            return SendResult(response.status_code, None, "r")
        except httpx.HTTPError as exc:
            return SendResult(None, type(exc).__name__, "r")


class ListSink:
    def __init__(self) -> None:
        self.records: list[RequestRecord] = []

    def write(self, record: RequestRecord) -> None:
        self.records.append(record)


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, -(-len(ordered) * q // 100) - 1))]


async def run_level(rps: float, seconds: float) -> dict:
    schedule = LoadSchedule.from_durations(rps, [seconds])
    sink = ListSink()
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{PORT}", timeout=30, limits=CONNECTION_LIMITS
    ) as client:
        generator = LoadGenerator(schedule, MessageMix(42), HttpSender(client), sink, SystemClock())
        started = asyncio.get_event_loop().time()
        await generator.run()
        wall = asyncio.get_event_loop().time() - started
    lags = [r.lag_ms for r in sink.records]
    latencies = [r.latency_ms for r in sink.records]
    errors = sum(1 for r in sink.records if r.status != 201)
    return {
        "target_rps": rps,
        "scheduled": schedule.request_count(),
        "recorded": len(sink.records),
        "errors": errors,
        "wall_s": round(wall, 2),
        "lag_ms_p50": round(statistics.median(lags), 2),
        "lag_ms_p95": round(percentile(lags, 95), 2),
        "lag_ms_p99": round(percentile(lags, 99), 2),
        "lag_ms_max": round(max(lags), 2),
        "latency_ms_p50": round(statistics.median(latencies), 2),
        "latency_ms_p95": round(percentile(latencies, 95), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=10.0)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    server = multiprocessing.Process(target=serve, daemon=True)
    server.start()
    import time

    time.sleep(1)
    results = []
    try:
        for rps in (50, 100, 300, 600, 1000, 1500, 2000):
            row = asyncio.run(run_level(rps, args.seconds))
            results.append(row)
            print(json.dumps(row))
    finally:
        server.terminate()
    (args.out / "loadgen-ceiling.json").write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
