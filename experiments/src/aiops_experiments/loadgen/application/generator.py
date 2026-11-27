"""열린 루프 부하 실행.

예약 시각마다 송신 작업을 띄우고 응답을 기다리지 않음. 종료 시각 이후 신규 발사 중단, 진행 중 요청은 완료까지 대기.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Protocol

from aiops_experiments.loadgen.domain.record import RequestRecord, SendResult
from aiops_experiments.loadgen.domain.schedule import LoadSchedule
from aiops_experiments.loadgen.domain.workload import MessageMix, MessagePayload


class Clock(Protocol):
    def monotonic(self) -> float: ...

    def utc_now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utc_now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


async def sleep_until(clock: Clock, deadline: float) -> None:
    delay = deadline - clock.monotonic()
    if delay > 0:
        await clock.sleep(delay)


class MessageSender(Protocol):
    async def send(self, payload: MessagePayload) -> SendResult: ...


class RecordSink(Protocol):
    def write(self, record: RequestRecord) -> None: ...


class LoadGenerator:
    def __init__(
        self,
        schedule: LoadSchedule,
        mix: MessageMix,
        sender: MessageSender,
        sink: RecordSink,
        clock: Clock | None = None,
    ) -> None:
        self.schedule = schedule
        self.mix = mix
        self._sender = sender
        self._sink = sink
        self._clock = clock or SystemClock()
        self.payload_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.record_count = 0

    async def run(self, start: float | None = None) -> None:
        """start: 시작 시각(clock.monotonic 기준). 실행기와 구간 경계를 맞출 때 지정."""
        start = self._clock.monotonic() if start is None else start
        in_flight: set[asyncio.Task[None]] = set()
        try:
            for offset in self.schedule.send_offsets():
                await sleep_until(self._clock, start + offset)
                window = self.schedule.window_at(offset).window_id
                payload = self.mix.next_payload()
                self.payload_counts[window][payload.kind] += 1
                task = asyncio.create_task(self._send_one(payload, window, start + offset))
                in_flight.add(task)
                task.add_done_callback(in_flight.discard)
            if in_flight:
                await asyncio.gather(*in_flight)
        finally:
            for task in in_flight:
                task.cancel()
            if in_flight:
                await asyncio.gather(*in_flight, return_exceptions=True)

    async def _send_one(self, payload: MessagePayload, window: str, scheduled: float) -> None:
        sent = self._clock.monotonic()
        sent_at = self._clock.utc_now()
        result = await self._sender.send(payload)
        finished = self._clock.monotonic()
        self._sink.write(
            RequestRecord(
                ts=sent_at.isoformat(timespec="milliseconds"),
                window=window,
                status=result.status,
                latency_ms=round((finished - sent) * 1000, 1),
                error_code=result.error_code,
                request_id=result.request_id,
                lag_ms=round(max(0.0, sent - scheduled) * 1000, 1),
            )
        )
        self.record_count += 1
