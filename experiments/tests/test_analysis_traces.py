from __future__ import annotations

import json
from pathlib import Path

from aiops_experiments.analysis.traces import deepest_error, load_spans, summarize_phase_traces


def span(
    trace: str, span_id: str, parent: str, service: str, name: str, start: int, end: int, **kw: object
) -> dict:
    attributes = [{"key": k, "value": {"intValue": v}} for k, v in kw.get("attrs", {}).items()]  # type: ignore[union-attr]
    return {
        "service": service,
        "span": {
            "traceId": trace,
            "spanId": span_id,
            "parentSpanId": parent,
            "name": name,
            "kind": kw.get("kind", 1),
            "startTimeUnixNano": str(start),
            "endTimeUnixNano": str(end),
            "status": {"code": 2} if kw.get("error") else {},
            "attributes": attributes,
        },
    }


def write_export(path: Path, items: list[dict]) -> None:
    by_service: dict[str, list[dict]] = {}
    for item in items:
        by_service.setdefault(item["service"], []).append(item["span"])
    export = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": svc}}]},
                "scopeSpans": [{"spans": spans}],
            }
            for svc, spans in by_service.items()
        ]
    }
    path.write_text(json.dumps(export) + "\n")


def test_deepest_error_points_to_downstream_cause(tmp_path: Path) -> None:
    items = [
        span(
            "t1",
            "a",
            "",
            "chat-api",
            "POST /v1/conversations/{id}/messages",
            0,
            10,
            kind=2,
            attrs={"http.response.status_code": 504},
            error=True,
        ),
        span("t1", "b", "a", "agent-orchestrator", "chat aiops-chat-small", 1, 9, error=True),
        span("t1", "c", "b", "llm-gateway", "POST", 2, 8, error=True),
    ]
    path = tmp_path / "traces.jsonl"
    write_export(path, items)
    spans = load_spans(path)
    cause = deepest_error([s for s in spans if s.trace_id == "t1"])
    assert cause is not None and cause.service == "llm-gateway"


def test_phase_summary_counts_only_traces_started_in_phase(tmp_path: Path) -> None:
    items = [
        span("t1", "a", "", "chat-api", "POST m", 100, 200, kind=2, attrs={"http.response.status_code": 504}),
        span("t1", "b", "a", "usage-service", "POST /v1/quota-reservations", 110, 190, kind=2, error=True),
        span("t2", "x", "", "chat-api", "POST m", 500, 600, kind=2, attrs={"http.response.status_code": 201}),
    ]
    path = tmp_path / "traces.jsonl"
    write_export(path, items)
    summary = summarize_phase_traces(load_spans(path), "inject", 0, 300)
    assert summary.edge_traces == 1
    assert summary.edge_status == {"504": 1}
    assert summary.deepest_error_location == {"usage-service | POST /v1/quota-reservations": 1}
