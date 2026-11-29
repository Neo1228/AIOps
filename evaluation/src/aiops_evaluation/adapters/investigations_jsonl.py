"""Investigation 결과 JSONL 읽기 (공유 계약: contracts/events/investigation-export.v1.schema.json).

채점 사용 필드만 해석: 식별·시작 시각·방식·장애 주입 설정·상태·원인 서비스·조회 실패·누락 근거·주입 기록·복구·토큰·시간·
도구 호출 수. 선택 필드(Phase 6): `knowledge_mode`, `knowledge_items`(종류별 서비스).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from aiops_evaluation.adapters.timestamps import parse_timestamp
from aiops_evaluation.domain.investigation import InjectedFault, InvestigationError, InvestigationResult

REQUIRED_FIELDS = (
    "investigation_id",
    "incident_id",
    "run_id",
    "incident_started_at",
    "label",
    "mode",
    "fault_profile",
    "status",
    "root_cause",
    "lookup_failures",
    "missing_evidence",
    "injected_faults",
    "lease_recoveries",
    "llm_tokens",
    "tool_calls",
    "duration_ms",
)


def _integer(record: dict[str, Any], name: str) -> int:
    value = record[name]
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvestigationError(f"{name} must be an integer: {value!r}")
    return value


def _list(record: dict[str, Any], name: str) -> list[Any]:
    value = record[name]
    if not isinstance(value, list):
        raise InvestigationError(f"{name} must be an array")
    return value


def parse_investigation(record: dict[str, Any]) -> InvestigationResult:
    missing = [name for name in REQUIRED_FIELDS if name not in record]
    if missing:
        raise InvestigationError(f"missing fields {missing}")
    cause = record["root_cause"]
    if cause is not None and (not isinstance(cause, dict) or not isinstance(cause.get("service"), str)):
        raise InvestigationError("root_cause must be null or an object with service")
    faults = tuple(
        InjectedFault(str(item["kind"]), str(item["target"]), str(item["effect"]))
        for item in _list(record, "injected_faults")
    )
    duration = record["duration_ms"]
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, int | float)):
        raise InvestigationError(f"duration_ms must be a number or null: {duration!r}")
    items = record.get("knowledge_items", [])
    if not isinstance(items, list):
        raise InvestigationError("knowledge_items must be an array")

    def services(kind: str) -> frozenset[str]:
        return frozenset(
            str(s) for item in items if item.get("kind") == kind for s in item.get("services", [])
        )

    return InvestigationResult(
        investigation_id=str(record["investigation_id"]),
        incident_id=str(record["incident_id"]),
        run_id=str(record["run_id"]),
        incident_started_at=parse_timestamp(str(record["incident_started_at"])),
        label=str(record["label"]),
        mode=str(record["mode"]),
        fault_profile=record["fault_profile"],
        status=str(record["status"]),
        root_cause_service=cause["service"] if cause else None,
        lookup_failures=len(_list(record, "lookup_failures")),
        missing_evidence=len(_list(record, "missing_evidence")),
        injected_faults=faults,
        lease_recoveries=_integer(record, "lease_recoveries"),
        llm_tokens=_integer(record, "llm_tokens"),
        duration_ms=float(duration) if duration is not None else None,
        tool_calls=_integer(record, "tool_calls"),
        knowledge_mode=record.get("knowledge_mode"),
        knowledge_items=len(items),
        episode_services=services("EPISODE"),
        refuted_services=services("REFUTATION"),
    )


def read_investigations(path: Path) -> Iterator[InvestigationResult]:
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield parse_investigation(json.loads(line))
            except (json.JSONDecodeError, InvestigationError, KeyError, ValueError, TypeError) as exc:
                raise InvestigationError(f"{path}:{number}: {exc}") from exc
