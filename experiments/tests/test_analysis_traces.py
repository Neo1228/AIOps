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


def test_parser_accepts_string_int_attributes_enum_names_and_links(tmp_path: Path) -> None:
    from aiops_experiments.analysis.traces import build_tree, group_by_trace, linked_traces, read_spans

    export = {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "svc"}}]},
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "t1",
                                "spanId": "a",
                                "name": "root",
                                "kind": "SPAN_KIND_SERVER",
                                "startTimeUnixNano": "1",
                                "endTimeUnixNano": "2",
                                "status": {"code": "STATUS_CODE_ERROR"},
                                "attributes": [{"key": "n", "value": {"intValue": "504"}}],
                            },
                            {
                                "traceId": "t2",
                                "spanId": "b",
                                "parentSpanId": "missing",
                                "name": "consumer",
                                "kind": 5,
                                "startTimeUnixNano": "3",
                                "endTimeUnixNano": "4",
                                "links": [{"traceId": "t1", "spanId": "a"}],
                            },
                        ]
                    }
                ],
            }
        ]
    }
    path = tmp_path / "traces.jsonl"
    path.write_text("not json\n" + json.dumps(export) + "\n")
    bad: list[int] = []

    spans = list(read_spans([path], lambda _path, number, _error: bad.append(number)))
    traces = group_by_trace(spans)

    assert bad == [1]
    root, consumer = spans
    assert (root.kind, root.kind_name, root.error, root.attributes["n"]) == (2, "SERVER", True, 504)
    assert consumer.kind_name == "CONSUMER" and consumer.links == (("t1", "a"),)
    assert [s.span_id for s in build_tree(traces["t2"]).orphans] == ["b"]
    assert linked_traces({"t1"}, traces) == {"t1", "t2"}
    import pytest

    with pytest.raises(json.JSONDecodeError):
        list(read_spans([path]))


def test_trace_check_cli_prints_tree_and_exit_codes(tmp_path: Path, capsys) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "trace_check", Path(__file__).resolve().parents[1] / "tools/trace_check.py"
    )
    assert spec and spec.loader
    trace_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trace_check)
    path = tmp_path / "traces.jsonl"
    write_export(
        path,
        [
            span("t1", "a", "", "chat-api", "POST m", 0, 10_000_000, kind=2),
            span("t1", "b", "a", "usage-service", "POST q", 1, 9_000_000, error=True),
            span("t1", "c", "zz", "llm-gateway", "orphan", 2, 8_000_000),
        ],
    )

    assert trace_check.main([str(path), "--list"]) == 0
    assert (
        "t1 spans=3 root=[chat-api] POST m services=chat-api -> usage-service -> llm-gateway"
        in capsys.readouterr().out
    )
    assert trace_check.main([str(path), "--trace-id", "t1", "--strict"]) == 1
    out = capsys.readouterr().out
    assert "parent_missing=1" in out and "  [usage-service] INTERNAL POST q" in out
    assert "STATUS_ERROR" in out and "PARENT_MISSING(zz)" in out
    assert trace_check.main([str(path), "--trace-id", "nope"]) == 2
