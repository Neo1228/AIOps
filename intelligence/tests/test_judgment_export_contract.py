"""판정 내보내기 계약(contracts/events/judgment-export.v1.schema.json) 생산자 측 검사.

jsonschema 의존 없이 계약 파일이 쓰는 키워드만 검사 (type, enum, const, required, properties,
additionalProperties, items, minimum, minLength, format date-time·uuid, allOf, if/then).
"""

from __future__ import annotations

import contextlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from factories import T0, TickingClock, make_event, make_run
from in_memory_correlation import (
    InMemoryIncidentRepository,
    InMemoryJudgmentRepository,
    InMemoryTextIncidentMatcher,
)
from in_memory_evidence import InMemoryEvidenceRepository
from in_memory_ingestion import InMemoryEventRepository

from incident_intelligence.correlation.application.classify_events import ClassifyEvents
from incident_intelligence.correlation.application.export_judgments import (
    EXPORT_FIELDS,
    OPTIONAL_EXPORT_FIELDS,
    export_judgments,
)
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.evidence.domain.evidence import (
    EventEvidence,
    EvidenceKind,
    RootCauseCandidate,
    SpanStep,
    TraceLink,
)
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


def _export(method: FingerprintMethod) -> list[dict[str, Any]]:
    events = InMemoryEventRepository()
    incidents = InMemoryIncidentRepository()
    judgments = InMemoryJudgmentRepository(events)
    evidence = InMemoryEvidenceRepository()
    events.save_run(make_run("r-1", 0))
    traced = make_event("r-1", "logs/chat-api.log:3", "timeout")
    unexplained = make_event("r-1", "logs/chat-api.log:4", "timeout")
    rejected = make_event(
        "r-1",
        "load.jsonl:9",
        "http_response status=400",
        "INVALID_MESSAGE",
        ErrorCategory.POLICY_REJECTION,
    )
    events.add_events([traced, unexplained, rejected])
    evidence.replace_run(
        "r-1",
        [
            EventEvidence(
                traced.event_id,
                "r-1",
                EvidenceKind.TRACE,
                RootCauseCandidate("llm-provider", "POST /v1/chat/completions", "timeout"),
                T0,
                0.3,
                trace_id="0971d5eace0748ccf10549bde9f74173",
                trace_link=TraceLink.EVENT_TRACE_ID,
                span_path=(SpanStep("aa00000000000001", "chat-api", "POST", 10.0, True),),
            ),
            EventEvidence(
                unexplained.event_id,
                "r-1",
                EvidenceKind.NONE,
                None,
                T0,
                0.1,
                absence_reason="trace_not_found; no_metric_signal",
            ),
        ],
    )
    ClassifyEvents(
        events,
        incidents,
        incidents,
        judgments,
        contextlib.nullcontext,
        TickingClock(),
        evidence=evidence,
        text_matcher=InMemoryTextIncidentMatcher(incidents),
    ).execute(method)
    return export_judgments(judgments, method)


@pytest.mark.parametrize("method", list(FingerprintMethod))
def test_exported_lines_satisfy_contract_schema(method: FingerprintMethod) -> None:
    records = _export(method)

    assert records
    for record in records:
        assert schema_errors(json.loads(json.dumps(record)), SCHEMA) == []


def test_export_fields_match_contract_in_order() -> None:
    assert list(EXPORT_FIELDS) == SCHEMA["required"]
    assert [*EXPORT_FIELDS, *OPTIONAL_EXPORT_FIELDS] == list(SCHEMA["properties"])


@pytest.mark.parametrize(
    "method",
    [method for method in FingerprintMethod if not method.uses_evidence and not method.uses_text_retrieval],
)
def test_phase1_methods_export_only_required_fields(method: FingerprintMethod) -> None:
    assert all(list(record) == list(EXPORT_FIELDS) for record in _export(method))


def test_a7_export_records_candidate_evidence_and_deferred_decision() -> None:
    records = {record["source"]: record for record in _export(FingerprintMethod.A7)}

    traced = records["logs/chat-api.log:3"]
    assert traced["root_cause_candidate"] == {
        "service": "llm-provider",
        "operation": "POST /v1/chat/completions",
        "error_type": "timeout",
    }
    assert traced["evidence_ref"]["span_ids"] == ["aa00000000000001"]
    deferred = records["logs/chat-api.log:4"]
    assert (deferred["decision"], deferred["incident_id"], deferred["root_cause_candidate"]) == (
        "DEFERRED",
        None,
        None,
    )
    assert deferred["evidence_ref"]["reason"] == "trace_not_found; no_metric_signal"
    assert records["load.jsonl:9"]["decision"] == "IGNORED"


def test_a4_export_records_match_score_only_on_incident_creating_decisions() -> None:
    records = _export(FingerprintMethod.A4)

    assert all(list(record) == [*EXPORT_FIELDS, "match_score"] for record in records)
    assert {record["decision"]: record["match_score"] for record in records} == {
        "NEW": None,
        "ATTACHED": None,
        "IGNORED": None,
    }


@pytest.mark.parametrize("example", SCHEMA["examples"])
def test_contract_examples_satisfy_schema(example: dict[str, Any]) -> None:
    assert schema_errors(example, SCHEMA) == []


def test_contract_rejects_deferred_line_with_incident() -> None:
    deferred = next(example for example in SCHEMA["examples"] if example["decision"] == "DEFERRED")

    errors = schema_errors({**deferred, "incident_id": "6f1d2c3b-8a9e-4b7c-9d0e-1a2b3c4d5e6f"}, SCHEMA)

    assert any("incident_id" in error for error in errors)
