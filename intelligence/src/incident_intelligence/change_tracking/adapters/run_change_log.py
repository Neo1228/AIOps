"""`experiments/runs/<run_id>/changes.jsonl` 읽기 (읽기 전용, 계약: contracts/events/configuration-change.v1.schema.json)."""

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from incident_intelligence.change_tracking.domain.change import ChangeEvent, ChangeKind, ChangeSource
from incident_intelligence.ingestion.domain.log_line import parse_timestamp

CHANGE_LOG_FILE = "changes.jsonl"
REQUIRED_FIELDS = (
    "changed_at",
    "target_service",
    "kind",
    "key",
    "previous_value",
    "new_value",
    "version",
    "actor",
)


def change_of_record(
    record: dict[str, Any],
    source: ChangeSource,
    source_ref: str,
    new_id: Callable[[], uuid.UUID] = uuid.uuid4,
) -> ChangeEvent:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise ValueError(f"변경 기록 필드 누락 {missing}")
    version = record["version"]
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
        raise ValueError(f"version은 정수 또는 null: {version!r}")
    return ChangeEvent(
        change_id=new_id(),
        kind=ChangeKind(record["kind"]),
        target_service=str(record["target_service"]),
        key=str(record["key"]),
        previous_value=record["previous_value"],
        new_value=str(record["new_value"]),
        version=version,
        changed_at=parse_timestamp(str(record["changed_at"])),
        actor=record["actor"],
        source=source,
        source_ref=source_ref,
    )


class RunChangeLogReader:
    def __init__(self, runs_dir: Path, new_id: Callable[[], uuid.UUID] = uuid.uuid4) -> None:
        self._runs_dir = runs_dir
        self._new_id = new_id

    def read_changes(self, run_id: str) -> list[ChangeEvent] | None:
        directory = self._runs_dir / run_id
        if not directory.is_dir():
            raise FileNotFoundError(f"관측 디렉터리 부재: {directory}")
        path = directory / CHANGE_LOG_FILE
        if not path.is_file():
            return None
        changes = []
        with path.open(encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                source_ref = f"{run_id}/{CHANGE_LOG_FILE}:{number}"
                try:
                    record = json.loads(line)
                    changes.append(
                        change_of_record(record, ChangeSource.RUN_CHANGE_LOG, source_ref, self._new_id)
                    )
                except (json.JSONDecodeError, ValueError, TypeError) as error:
                    raise ValueError(f"{source_ref}: {error}") from error
        return changes
