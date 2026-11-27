"""고정 RPS 열린 루프(open-loop) 요청 일정과 관측 구간(window).

- 요청 i의 예약 발사 시각: 시작 + i / rps. 이전 요청의 응답 대기와 무관 (동시 요청 수 상한 없음).
  닫힌 루프(동시성 고정)는 대상 지연 증가 시 발사 속도가 함께 줄어 장애 증상을 가림 (coordinated omission)
- 구간: 고정 길이 시간 구간, id는 순서 기반 중립 이름 `w1..wN`. 실험 단계와 무관한 경계 →
  관측 데이터에서 주입 시작·종료 시각 추론 불가. 단계와 구간의 대응은 정답 파일 한정 (AGENTS.md R4)
"""

from __future__ import annotations

import bisect
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

_EPSILON = 1e-9


def window_id(index: int) -> str:
    """0부터 시작하는 구간 순번의 중립 id."""
    if index < 0:
        raise ValueError("window index must be >= 0")
    return f"w{index + 1}"


@dataclass(frozen=True)
class Window:
    window_id: str
    start_seconds: float
    end_seconds: float

    def __post_init__(self) -> None:
        if not 0 <= self.start_seconds < self.end_seconds:
            raise ValueError(f"window {self.window_id}: start must be >= 0 and < end")


@dataclass(frozen=True)
class LoadSchedule:
    rps: float
    windows: tuple[Window, ...]

    def __post_init__(self) -> None:
        if self.rps <= 0:
            raise ValueError("rps must be > 0")
        if not self.windows:
            raise ValueError("at least one window required")
        if self.windows[0].start_seconds != 0:
            raise ValueError("first window must start at 0")
        for previous, current in zip(self.windows, self.windows[1:], strict=False):
            if abs(previous.end_seconds - current.start_seconds) > _EPSILON:
                raise ValueError(f"windows must be contiguous: {previous.window_id} -> {current.window_id}")

    @classmethod
    def from_durations(cls, rps: float, durations_seconds: Sequence[float]) -> LoadSchedule:
        windows: list[Window] = []
        start = 0.0
        for index, duration in enumerate(durations_seconds):
            if duration <= 0:
                raise ValueError("window duration must be > 0")
            windows.append(Window(window_id(index), start, start + duration))
            start += duration
        return cls(rps, tuple(windows))

    @classmethod
    def uniform(cls, rps: float, total_seconds: float, window_seconds: float) -> LoadSchedule:
        """고정 길이 구간 분할. 마지막 구간만 짧을 수 있음."""
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        if total_seconds <= 0:
            raise ValueError("total_seconds must be > 0")
        durations: list[float] = []
        while (start := len(durations) * window_seconds) < total_seconds - _EPSILON:
            durations.append(min(window_seconds, total_seconds - start))
        return cls.from_durations(rps, durations)

    @property
    def duration_seconds(self) -> float:
        return self.windows[-1].end_seconds

    def send_offsets(self) -> Iterator[float]:
        """예약 발사 시각(시작 기준 초). 누적 덧셈 대신 i / rps 계산으로 부동소수 오차 누적 방지."""
        index = 0
        while (offset := index / self.rps) < self.duration_seconds - _EPSILON:
            yield offset
            index += 1

    def request_count(self) -> int:
        return sum(1 for _ in self.send_offsets())

    def window_at(self, offset_seconds: float) -> Window:
        if not 0 <= offset_seconds < self.duration_seconds:
            raise ValueError(f"offset {offset_seconds} outside schedule 0..{self.duration_seconds}")
        starts = [window.start_seconds for window in self.windows]
        return self.windows[bisect.bisect_right(starts, offset_seconds + _EPSILON) - 1]
