"""판정 내보내기 계약(contracts/events/judgment-export.v1.schema.json) 소비자 측 검사.

jsonschema 의존 없이 계약 파일이 쓰는 키워드만 검사 (type, enum, const, required, properties,
additionalProperties, items, minimum, minLength, format date-time·uuid, allOf, if/then).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from aiops_evaluation.adapters.judgments_jsonl import OPTIONAL_FIELDS, REQUIRED_FIELDS, parse_judgment
from aiops_evaluation.domain.metrics import LabelledEvent, coverage
from aiops_evaluation.domain.split import Split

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
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors += schema_errors(item, schema["items"], f"{path}[{index}]")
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


EXAMPLE = SCHEMA["examples"][0]


def test_contract_example_line_is_valid_and_parses() -> None:
    assert schema_errors(EXAMPLE, SCHEMA) == []

    judgment = parse_judgment(json.loads(json.dumps(EXAMPLE)))

    assert judgment.decision == EXAMPLE["decision"]
    assert judgment.repeat_of == EXAMPLE["repeat_of"]


def test_reader_required_fields_match_contract_in_order() -> None:
    assert list(REQUIRED_FIELDS) == SCHEMA["required"]
    assert [*REQUIRED_FIELDS, *OPTIONAL_FIELDS] == list(SCHEMA["properties"])


@pytest.mark.parametrize("example", SCHEMA["examples"])
def test_contract_examples_are_valid_and_parse(example: dict[str, Any]) -> None:
    assert schema_errors(example, SCHEMA) == []

    judgment = parse_judgment(json.loads(json.dumps(example)))

    assert (judgment.method, judgment.decision) == (example["method"], example["decision"])


def test_deferred_contract_line_counts_as_deferred_in_coverage() -> None:
    events = [
        LabelledEvent(
            parse_judgment(example), "NOISE", Split.TRAIN, datetime.fromisoformat(example["observed_at"])
        )
        for example in SCHEMA["examples"]
    ]

    score = coverage(events)

    assert (score.decided, score.total) == (3, 4)
    assert score.deferred_decisions == {"DEFERRED": 1}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"llm_tokens": 1.5}, "llm_tokens"),
        ({"decision": "REPEAT", "repeat_of": None}, "repeat_of"),
        ({"observed_at": "2026-11-27T05:12:41"}, "observed_at"),
        ({"extra": 1}, "unexpected extra"),
        ({"method": "a7", "root_cause_candidate": {"service": "s"}}, "missing operation"),
        ({"decision": "DEFERRED", "repeat_of": None}, "incident_id"),
        ({"method": "a4", "match_score": -0.1}, "match_score"),
    ],
)
def test_contract_check_rejects_invalid_lines(change: dict[str, Any], expected: str) -> None:
    errors = schema_errors({**EXAMPLE, **change}, SCHEMA)

    assert any(expected in error for error in errors)
