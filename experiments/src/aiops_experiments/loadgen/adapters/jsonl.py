"""요청 결과 JSONL 기록. 한 줄마다 flush → 실행 중단 시에도 기록분 보존."""

from __future__ import annotations

import json
from pathlib import Path
from types import TracebackType

from aiops_experiments.loadgen.domain.record import RequestRecord

LOAD_FILE_NAME = "load.jsonl"


class JsonlRecordSink:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._file = path.open("x", encoding="utf-8")  # 기존 파일 덮어쓰기 금지

    def write(self, record: RequestRecord) -> None:
        self._file.write(json.dumps(record.to_json(), ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> JsonlRecordSink:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()
