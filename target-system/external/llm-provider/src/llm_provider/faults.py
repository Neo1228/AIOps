"""장애 주입 상태.

- 모든 주입에 TTL 필수, 만료 시 자동 해제 (AGENTS.md R6)
- 주입 이름은 메커니즘 기준 (AGENTS.md R4)
- latency_ms: 업스트림 호출 전 지연
- error_rate: 업스트림 호출 전 503 응답 비율
- drop_response_rate: 업스트림 호출 완료 후 응답 유실 비율
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

MAX_LATENCY_MS = 60_000
MAX_TTL_SECONDS = 1_800


@dataclass(frozen=True)
class Fault:
    latency_ms: int
    error_rate: float
    drop_response_rate: float
    expires_at: float  # clock 기준 시각


class FaultState:
    """현재 활성 장애 주입 보관소. 스레드 안전."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, seed: int | None = None) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._fault: Fault | None = None
        self._random = random.Random(seed)

    def set(
        self,
        latency_ms: int,
        error_rate: float,
        ttl_seconds: int,
        drop_response_rate: float = 0.0,
    ) -> Fault:
        if not 0 <= latency_ms <= MAX_LATENCY_MS:
            raise ValueError(f"latency_ms must be within 0..{MAX_LATENCY_MS}")
        if not 0.0 <= error_rate <= 1.0:
            raise ValueError("error_rate must be within 0.0..1.0")
        if not 0.0 <= drop_response_rate <= 1.0:
            raise ValueError("drop_response_rate must be within 0.0..1.0")
        if not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
            raise ValueError(f"ttl_seconds must be within 1..{MAX_TTL_SECONDS}")
        fault = Fault(latency_ms, error_rate, drop_response_rate, self._clock() + ttl_seconds)
        with self._lock:
            self._fault = fault
        return fault

    def clear(self) -> None:
        with self._lock:
            self._fault = None

    def current(self) -> Fault | None:
        with self._lock:
            if self._fault is not None and self._clock() >= self._fault.expires_at:
                self._fault = None
            return self._fault

    def remaining_seconds(self, fault: Fault) -> float:
        return max(0.0, fault.expires_at - self._clock())

    def should_fail(self, fault: Fault) -> bool:
        return self._draw(fault.error_rate)

    def should_drop_response(self, fault: Fault) -> bool:
        return self._draw(fault.drop_response_rate)

    def _draw(self, rate: float) -> bool:
        if rate <= 0.0:
            return False
        with self._lock:
            return self._random.random() < rate
