"""판정 내보내기 계약(contracts/events/judgment-export.v1.schema.json) 생산자 측 검사.

jsonschema 의존 없이 계약 파일이 쓰는 키워드만 검사 (type, enum, const, required, properties,
additionalProperties, minimum, minLength, format date-time·uuid, allOf, if/then).
"""

from __future__ import annotations

import contextlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from factories import TickingClock, make_event, make_run
from in_memory_correlation import InMemoryIncidentRepository, InMemoryJudgmentRepository
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.application.export_judgments import EXPORT_FIELDS, export_judgments
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.ingestion.domain.event import ErrorCategory

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts/events/judgment-export.v1.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
JSON_TYPES = {
    "object": dict,
    "string": str,
    "number": (int, float),
    "integer": int,
    "null": type(None),
    "array": list,
    "boolean": bool,
}


def _type_matches(value: Any, name: str) -> bool:
    if isinstance(value, bool) and name in ("number", "integer"):
        return False
    return isinstance(value, JSON_TYPES[name])


def _format_matches(value: Any, name: str) -> bool:
    if not isinstance(value, str):
        return True
    try:
        if name == "date-time":
            return datetime.fromisoformat(value).tzinfo is not None
        if name == "uuid":
            return str(UUID(value)) == value
    except ValueError:
        return False
    return True


def schema_errors(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errors: list[str] = []
    types = schema.get("type")
    if types is not None:
        names = [types] if isinstance(types, str) else types
        if not any(_type_matches(value, name) for name in names):
            return [f"{path}: type {type(value).__name__} not in {names}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in enum")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} != const")
    if "format" in schema and not _format_matches(value, schema["format"]):
        errors.append(f"{path}: {value!r} not {schema['format']}")
    if "minimum" in schema and isinstance(value, int | float) and value < schema["minimum"]:
        errors.append(f"{path}: {value!r} < minimum")
    if "minLength" in schema and isinstance(value, str) and len(value) < schema["minLength"]:
        errors.append(f"{path}: shorter than minLength")
    if isinstance(value, dict):
        errors += [f"{path}: missing {name}" for name in schema.get("required", []) if name not in value]
        properties = schema.get("properties", {})
        for name, item in value.items():
            if name in properties:
                errors += schema_errors(item, properties[name], f"{path}.{name}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected {name}")
    for sub in schema.get("allOf", []):
        errors += schema_errors(value, sub, path)
    if "if" in schema and not schema_errors(value, schema["if"], path):
        errors += schema_errors(value, schema.get("then", {}), path)
    return errors


def _export(method: FingerprintMethod) -> list[dict[str, Any]]:
    events = InMemoryEventRepository()
    incidents = InMemoryIncidentRepository()
    judgments = InMemoryJudgmentRepository(events)
    events.save_run(make_run("r-1", 0))
    events.add_events(
        [
            make_event("r-1", "logs/chat-api.log:3", "timeout"),
            make_event(
                "r-1",
                "load.jsonl:9",
                "http_response status=400",
                "INVALID_MESSAGE",
                ErrorCategory.POLICY_REJECTION,
            ),
        ]
    )
    ClassifyEvents(events, incidents, incidents, judgments, contextlib.nullcontext, TickingClock()).execute(
        method
    )
    return export_judgments(judgments, method)


@pytest.mark.parametrize("method", list(FingerprintMethod))
def test_exported_lines_satisfy_contract_schema(method: FingerprintMethod) -> None:
    records = _export(method)

    assert records
    for record in records:
        assert schema_errors(json.loads(json.dumps(record)), SCHEMA) == []


def test_export_fields_match_contract_in_order() -> None:
    assert list(EXPORT_FIELDS) == SCHEMA["required"] == list(SCHEMA["properties"])
