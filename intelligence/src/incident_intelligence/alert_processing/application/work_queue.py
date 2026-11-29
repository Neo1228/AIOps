"""그룹 작업 Worker (P5-03·P5-04): 획득 → 분석 → 완료, 실패 시 지연 재시도, 시도 상한 초과 시 DLQ.

| 결과 | 조건 | 작업 상태 |
| --- | --- | --- |
| DONE | 분석·완료 조건부 UPDATE 성공 | DONE (분석 중 후속 알림 있으면 PENDING) |
| RETRY | 분석·저장 오류, attempt < max_attempts | PENDING, available_at = now + 지수 지연 |
| DEAD | 오류 또는 lease 만료 재획득으로 attempt 상한 도달 | DEAD + DLQ 행 (`reprocess-dlq`로 재투입) |
| LEASE_LOST | 완료 시점 lease 상실 | 변경 없음 (다른 Worker 소유, 저장 롤백) |
| IDLE | 획득 가능 작업 없음 | — |
"""

import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from incident_intelligence.alert_processing.application.analyze_group import AnalyzeGroup
from incident_intelligence.alert_processing.application.ports import AlertQueue, LeaseLostError

DEFAULT_LEASE = timedelta(seconds=5)
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BASE = timedelta(milliseconds=200)
MAX_RETRY_DELAY = timedelta(seconds=5)
MAX_ERROR_LENGTH = 500


class WorkOutcome(StrEnum):
    DONE = "DONE"
    RETRY = "RETRY"
    DEAD = "DEAD"
    LEASE_LOST = "LEASE_LOST"
    IDLE = "IDLE"


@dataclass
class WorkerStats:
    outcomes: Counter[str] = field(default_factory=Counter)
    recovered: int = 0
    claim_ms: list[float] = field(default_factory=list)
    analysis_ms: list[float] = field(default_factory=list)


def retry_delay(attempt: int, base: timedelta = DEFAULT_RETRY_BASE) -> timedelta:
    """attempt(1부터) 실패 후 지연: base × 2^(attempt-1), 상한 MAX_RETRY_DELAY."""
    return min(base * (2 ** max(0, attempt - 1)), MAX_RETRY_DELAY)


class AlertWorker:
    def __init__(
        self,
        queue: AlertQueue,
        analyze: AnalyzeGroup,
        owner: str,
        lease: timedelta = DEFAULT_LEASE,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_base: timedelta = DEFAULT_RETRY_BASE,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts는 1 이상")
        self._queue = queue
        self._analyze = analyze
        self._owner = owner
        self._lease = lease
        self._max_attempts = max_attempts
        self._retry_base = retry_base
        self._clock = clock
        self._timer = timer
        self.stats = WorkerStats()

    def run_once(self) -> WorkOutcome:
        started = self._timer()
        job = self._queue.claim(self._owner, self._clock(), self._lease)
        self.stats.claim_ms.append((self._timer() - started) * 1000.0)
        if job is None:
            return self._count(WorkOutcome.IDLE)
        if job.recovered:
            self.stats.recovered += 1
        if job.attempt > self._max_attempts:
            # lease 만료 재획득이 상한 초과 (분석 중 반복 종료되는 작업)
            self._queue.fail(
                job.group_key, self._owner, "max attempts exceeded (lease expiry)", self._clock(), None
            )
            return self._count(WorkOutcome.DEAD)
        analyzing = self._timer()
        try:
            self._analyze.queued(job.group_key, self._owner, job.attempt)
        except LeaseLostError:
            return self._count(WorkOutcome.LEASE_LOST)
        except Exception as error:  # 저장소 오류 종류는 어댑터별 (psycopg.Error 등)
            message = f"{type(error).__name__}: {error}"[:MAX_ERROR_LENGTH]
            now = self._clock()
            if job.attempt >= self._max_attempts:
                self._queue.fail(job.group_key, self._owner, message, now, None)
                return self._count(WorkOutcome.DEAD)
            self._queue.fail(
                job.group_key, self._owner, message, now, now + retry_delay(job.attempt, self._retry_base)
            )
            return self._count(WorkOutcome.RETRY)
        self.stats.analysis_ms.append((self._timer() - analyzing) * 1000.0)
        return self._count(WorkOutcome.DONE)

    def _count(self, outcome: WorkOutcome) -> WorkOutcome:
        self.stats.outcomes[outcome.value] += 1
        return outcome
