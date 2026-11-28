"""변경 후보 순위 JSONL 읽기 (공유 계약: contracts/events/change-ranking-export.v1.schema.json).

채점 사용 필드만 읽음: Incident 식별·시작 시각·방식·후보 구간, 후보의 순위·항목·버전·변경 시각.
근거 필드(`root_cause_candidate`, `trace_path_services`, `match`)는 채점 미사용.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.timestamps import parse_timestamp
from aiops_evaluation.domain.change_ranking import ChangeRankingError, IncidentChangeRanking, RankedChange

REQUIRED_FIELDS = (
    "run_id",
    "incident_id",
    "method",
    "incident_started_at",
    "window_seconds",
    "root_cause_candidate",
    "trace_path_services",
    "candidates",
    "processing_ms",
)
CANDIDATE_FIELDS = ("rank", "key", "version", "changed_at")


def _number(record: dict[str, Any], name: str) -> float:
    value = record[name]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ChangeRankingError(f"{name} must be a number: {value!r}")
    return float(value)


def _candidate(record: dict[str, Any]) -> RankedChange:
    missing = [name for name in CANDIDATE_FIELDS if name not in record]
    if missing:
        raise ChangeRankingError(f"candidate missing fields {missing}")
    version = record["version"]
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
        raise ChangeRankingError(f"version must be an integer or null: {version!r}")
    return RankedChange(
        rank=int(record["rank"]),
        key=str(record["key"]),
        version=version,
        changed_at=parse_timestamp(str(record["changed_at"])),
    )


def parse_change_ranking(record: dict[str, Any]) -> IncidentChangeRanking:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise ChangeRankingError(f"missing fields {missing}")
    if not isinstance(record["candidates"], list):
        raise ChangeRankingError("candidates must be an array")
    return IncidentChangeRanking(
        run_id=str(record["run_id"]),
        incident_id=str(record["incident_id"]),
        method=str(record["method"]),
        incident_started_at=parse_timestamp(str(record["incident_started_at"])),
        window_seconds=_number(record, "window_seconds"),
        candidates=tuple(_candidate(candidate) for candidate in record["candidates"]),
        processing_ms=_number(record, "processing_ms"),
    )


def read_change_rankings(path: Path) -> Iterator[IncidentChangeRanking]:
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield parse_change_ranking(json.loads(line))
            except (json.JSONDecodeError, ChangeRankingError, ValueError, TypeError) as exc:
                raise ChangeRankingError(f"{path}:{number}: {exc}") from exc
