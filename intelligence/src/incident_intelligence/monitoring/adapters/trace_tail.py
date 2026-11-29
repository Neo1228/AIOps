"""Collector file exporter 출력(`infra/otel/output/traces.jsonl`) 증분 읽기 (읽기 전용, P7-02).

| 항목 | 규칙 |
| --- | --- |
| 첫 조회 | 파일 끝 `backfill_bytes` 앞부터 (첫 줄 일부는 JSON 오류로 건너뜀) |
| 이후 조회 | 직전 위치부터 완결된 줄만 (마지막 미완결 줄은 다음 조회) |
| 회전 | inode 변경 또는 크기 감소 = 새 파일 처음부터 (회전 직전 미읽은 구간 유실, 한계) |
| 보관 | trace 진입 시각이 마지막 조회 시각 − `retention` 이전이면 삭제 (메모리 상한) |
"""

import json
import os
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from incident_intelligence.evidence.adapters.otlp_trace_file import spans_of_document
from incident_intelligence.evidence.domain.trace import Span

DEFAULT_BACKFILL_BYTES = 16 * 1024 * 1024
DEFAULT_RETENTION = timedelta(minutes=15)


class TraceFileTail:
    def __init__(
        self,
        path: Path,
        backfill_bytes: int = DEFAULT_BACKFILL_BYTES,
        retention: timedelta = DEFAULT_RETENTION,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._path = path
        self._backfill = backfill_bytes
        self._retention = retention
        self._clock = clock
        self._inode: int | None = None
        self._offset = 0
        self._spans: dict[str, list[Span]] = defaultdict(list)
        self._starts: dict[str, int] = {}

    def traces_between(self, start: datetime, end: datetime) -> list[list[Span]] | None:
        if not self.poll():
            return None
        low, high = int(start.timestamp() * 1e9), int(end.timestamp() * 1e9)
        return [
            list(self._spans[trace_id])
            for trace_id, began in sorted(self._starts.items(), key=lambda item: (item[1], item[0]))
            if low <= began <= high
        ]

    def poll(self) -> bool:
        """새 줄 반영. 파일 부재면 False."""
        try:
            stat = os.stat(self._path)
        except FileNotFoundError:
            return False
        if self._inode is None:
            self._offset = max(0, stat.st_size - self._backfill)
        elif stat.st_ino != self._inode or stat.st_size < self._offset:
            self._offset = 0
        self._inode = stat.st_ino
        with open(self._path, "rb") as handle:
            handle.seek(self._offset)
            data = handle.read()
        complete = data.rfind(b"\n") + 1
        self._offset += complete
        for line in data[:complete].splitlines():
            self._add_line(line)
        self._prune()
        return True

    def _add_line(self, line: bytes) -> None:
        if not line.strip():
            return
        try:
            document = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(document, dict):
            return
        for span in spans_of_document(document):
            self._spans[span.trace_id].append(span)
            began = self._starts.get(span.trace_id)
            if began is None or span.start_ns < began:
                self._starts[span.trace_id] = span.start_ns

    def _prune(self) -> None:
        horizon = int((self._clock() - self._retention).timestamp() * 1e9)
        for trace_id in [trace_id for trace_id, began in self._starts.items() if began < horizon]:
            del self._starts[trace_id]
            del self._spans[trace_id]
