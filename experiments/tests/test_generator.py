from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from aiops_experiments.loadgen.application.generator import LoadGenerator
from aiops_experiments.loadgen.domain.record import RequestRecord, SendResult
from aiops_experiments.loadgen.domain.schedule import LoadSchedule
from aiops_experiments.loadgen.domain.workload import MessageMix, MessagePayload, PayloadKind


class ManualClock:
    """sleep 호출 시 즉시 시각 전진. 실제 대기 없는 결정적 시계."""

    def __init__(self) -> None:
        self.now = 100.0
        self._epoch = datetime(2026, 11, 27, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.now

    def utc_now(self) -> datetime:
        return self._epoch + timedelta(seconds=self.now)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)  # 이미 띄운 송신 작업 먼저 실행
        self.now += seconds


class RecordingSink:
    def __init__(self) -> None:
        self.records: list[RequestRecord] = []

    def write(self, record: RequestRecord) -> None:
        self.records.append(record)


class BlockingSender:
    """모든 예약 요청이 발사될 때까지 응답 보류. 닫힌 루프라면 첫 요청에서 정지."""

    def __init__(self, clock: ManualClock, expected: int) -> None:
        self.clock = clock
        self.expected = expected
        self.sent_at: list[float] = []
        self.payloads: list[MessagePayload] = []
        self._all_sent = asyncio.Event()

    async def send(self, payload: MessagePayload) -> SendResult:
        self.sent_at.append(self.clock.now)
        self.payloads.append(payload)
        if len(self.sent_at) == self.expected:
            self._all_sent.set()
        await self._all_sent.wait()
        return SendResult(201, None, f"req-{len(self.sent_at)}")


def _run(schedule: LoadSchedule, seed: int = 42) -> tuple[BlockingSender, RecordingSink, LoadGenerator]:
    clock = ManualClock()
    sender = BlockingSender(clock, schedule.request_count())
    sink = RecordingSink()
    generator = LoadGenerator(schedule, MessageMix(seed), sender, sink, clock)
    asyncio.run(generator.run(start=clock.now))
    return sender, sink, generator


def test_run_sends_at_fixed_rate_without_waiting_for_responses() -> None:
    sender, sink, _ = _run(LoadSchedule.from_durations(2.0, [3.0]))

    assert [round(t - 100.0, 6) for t in sender.sent_at] == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    assert len(sink.records) == 6
    assert all(record.lag_ms == 0.0 for record in sink.records)


def test_run_labels_records_with_window_of_scheduled_offset() -> None:
    _, sink, generator = _run(LoadSchedule.from_durations(1.0, [2, 3, 1]))

    assert sorted(record.window for record in sink.records) == ["w1"] * 2 + ["w2"] * 3 + ["w3"]
    assert {w: sum(c.values()) for w, c in generator.payload_counts.items()} == {"w1": 2, "w2": 3, "w3": 1}
    assert generator.record_count == 6


def test_run_selects_same_payloads_when_seed_is_same() -> None:
    first, _, _ = _run(LoadSchedule.from_durations(5.0, [2.0]), seed=11)
    second, _, _ = _run(LoadSchedule.from_durations(5.0, [2.0]), seed=11)

    assert first.payloads == second.payloads
    assert {payload.kind for payload in first.payloads} == {PayloadKind.VALID}


def test_record_contains_only_neutral_fields() -> None:
    _, sink, _ = _run(LoadSchedule.from_durations(1.0, [1.0]))

    assert set(sink.records[0].to_json()) == {
        "ts",
        "window",
        "status",
        "latency_ms",
        "error_code",
        "request_id",
        "lag_ms",
    }
