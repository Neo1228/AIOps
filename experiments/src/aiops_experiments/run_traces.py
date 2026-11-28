"""실행별 trace 추출: Collector file exporter 출력 → `experiments/runs/<run_id>/traces.jsonl.gz` (ADR-0014).

- 입력: `infra/otel/output/traces.jsonl`(현재 파일)과 회전 파일 `traces-*.jsonl`. OTLP JSON 한 줄 = 내보내기 1회
- 선택: span 시작 시각이 실행 구간 [started_at − 5 s, ended_at + 30 s] 안인 span만. 줄 형식(ResourceSpans 단위) 유지,
  범위 밖 span만 제거, span이 남지 않은 ResourceSpans·줄은 제외
- 메모리: 줄 단위 스트리밍(최대 줄 1개). 줄의 span 시작 시각 정규식 선검사 → 구간 밖 줄은 JSON 해석 생략,
  모든 span이 구간 안인 줄은 원문 그대로 기록
- 같은 함수를 실행기(실행 종료 시)와 기존 실행 보충 도구(`experiments/tools/extract_run_traces.py`)가 공유
"""

from __future__ import annotations

import asyncio
import gzip
import json
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

TRACE_FILE_NAME = "traces.jsonl.gz"
ACTIVE_TRACE_FILE = "traces.jsonl"
ROTATED_TRACE_GLOB = "traces-*.jsonl"
WINDOW_BEFORE = timedelta(seconds=5)
WINDOW_AFTER = timedelta(seconds=30)
FLUSH_TIMEOUT_SECONDS = 10.0
FLUSH_POLL_SECONDS = 0.5
TAIL_BYTES = 2 * 1024 * 1024  # 최대 줄(내보내기 1회) 실측 약 0.6 MB의 3배 이상
GZIP_LEVEL = 6
_START = re.compile(rb'"startTimeUnixNano"\s*:\s*"?(\d+)')
_END = re.compile(rb'"endTimeUnixNano"\s*:\s*"?(\d+)')


def to_unix_nanos(moment: datetime) -> int:
    return int(moment.timestamp()) * 1_000_000_000 + moment.microsecond * 1_000


@dataclass(frozen=True)
class TraceWindow:
    """span 선택 구간(양 끝 포함, Unix ns)."""

    start_ns: int
    end_ns: int

    def __post_init__(self) -> None:
        if self.start_ns > self.end_ns:
            raise ValueError("trace window start must not be after end")

    @classmethod
    def for_run(cls, started_at: datetime, ended_at: datetime) -> TraceWindow:
        return cls(to_unix_nanos(started_at - WINDOW_BEFORE), to_unix_nanos(ended_at + WINDOW_AFTER))

    def contains(self, unix_ns: int) -> bool:
        return self.start_ns <= unix_ns <= self.end_ns


@dataclass(frozen=True)
class TraceExtraction:
    spans: int
    lines: int
    bytes_written: int
    files_scanned: int


def collector_trace_files(traces_dir: Path) -> list[Path]:
    """회전 파일(이름 = 회전 시각, 사전순 = 시간순) 다음 현재 파일. 없는 파일 제외."""
    rotated = sorted(traces_dir.glob(ROTATED_TRACE_GLOB))
    active = traces_dir / ACTIVE_TRACE_FILE
    return [*rotated, *([active] if active.is_file() else [])]


def filter_export(export: dict[str, Any], window: TraceWindow) -> dict[str, Any] | None:
    """내보내기 1회(OTLP JSON)에서 구간 안 span만 남김. span이 없으면 None."""
    kept_resources = []
    for resource_spans in export.get("resourceSpans", []):
        kept_scopes = []
        for scope in resource_spans.get("scopeSpans", []):
            spans = [s for s in scope.get("spans", []) if window.contains(int(s["startTimeUnixNano"]))]
            if spans:
                kept_scopes.append({**scope, "spans": spans})
        if kept_scopes:
            kept_resources.append({**resource_spans, "scopeSpans": kept_scopes})
    return {**export, "resourceSpans": kept_resources} if kept_resources else None


def open_binary(path: Path) -> BinaryIO:
    """`.gz` 접미사면 gzip 해제, 아니면 평문. 바이너리 모드(줄 단위 읽기)."""
    if path.suffix == ".gz":
        return gzip.open(path, "rb")
    return path.open("rb")


def window_lines(sources: Iterable[Path], window: TraceWindow) -> Iterator[tuple[bytes, int]]:
    """구간 안 span이 있는 줄(필요 시 범위 밖 span 제거)과 그 span 수. 줄 단위 스트리밍."""
    for path in sources:
        with open_binary(path) as file:
            for raw in file:
                starts = [int(value) for value in _START.findall(raw)]
                inside = sum(window.contains(start) for start in starts)
                if inside == 0:
                    continue
                if inside == len(starts):
                    yield raw.rstrip(b"\r\n") + b"\n", inside
                    continue
                filtered = filter_export(json.loads(raw), window)
                if filtered is not None:
                    line = json.dumps(filtered, ensure_ascii=False, separators=(",", ":")) + "\n"
                    yield line.encode("utf-8"), inside


def _may_overlap(path: Path, window: TraceWindow) -> bool:
    """span은 종료 후 기록 → 마지막 수정 시각이 구간 시작보다 이른 파일엔 구간 span 없음."""
    return path.stat().st_mtime_ns >= window.start_ns


def extract_run_traces(sources: Iterable[Path], window: TraceWindow, destination: Path) -> TraceExtraction:
    """구간 span을 gzip 줄 파일로 기록(임시 파일 → 원자적 교체)."""
    candidates = [path for path in sources if _may_overlap(path, window)]
    temporary = destination.with_name(destination.name + ".tmp")
    spans = lines = 0
    with gzip.open(temporary, "wb", compresslevel=GZIP_LEVEL) as output:
        for line, count in window_lines(candidates, window):
            output.write(line)
            spans += count
            lines += 1
    os.replace(temporary, destination)
    return TraceExtraction(spans, lines, destination.stat().st_size, len(candidates))


def latest_end_ns(path: Path, tail_bytes: int = TAIL_BYTES) -> int | None:
    """파일 끝 `tail_bytes` 안 span 종료 시각 최댓값(마지막 기록 근사). span 없으면 None."""
    try:
        with path.open("rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - tail_bytes))
            ends = [int(value) for value in _END.findall(file.read())]
    except FileNotFoundError:
        return None
    return max(ends) if ends else None


def earliest_start_ns(path: Path) -> int | None:
    """첫 줄의 span 시작 시각 최솟값(파일 시작 근사). span 없으면 None."""
    with path.open("rb") as file:
        for raw in file:
            starts = [int(value) for value in _START.findall(raw)]
            if starts:
                return min(starts)
    return None


async def wait_for_flush(
    traces_dir: Path,
    ended_at: datetime,
    timeout_seconds: float = FLUSH_TIMEOUT_SECONDS,
    poll_seconds: float = FLUSH_POLL_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[bool, float]:
    """Collector 기록 대기: 종료 시각 ≥ ended_at인 span 기록까지(최대 timeout). → (확인 여부, 대기 초)."""
    target = to_unix_nanos(ended_at)
    active = traces_dir / ACTIVE_TRACE_FILE
    started = monotonic()
    while True:
        latest = latest_end_ns(active)
        waited = monotonic() - started
        if latest is not None and latest >= target:
            return True, round(waited, 1)
        if waited >= timeout_seconds:
            return False, round(waited, 1)
        await asyncio.sleep(poll_seconds)
