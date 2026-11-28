from __future__ import annotations

import asyncio
import gzip
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiops_experiments.analysis.traces import load_spans, summarize_run_traces
from aiops_experiments.run_traces import (
    TRACE_FILE_NAME,
    TraceWindow,
    collector_trace_files,
    extract_run_traces,
    filter_export,
    latest_end_ns,
    to_unix_nanos,
    wait_for_flush,
)
from aiops_experiments.runner.adapters.observation import RunTraceCollector

STARTED = datetime(2026, 1, 1, 1, 0, 0, tzinfo=UTC)  # 파일 수정 시각(현재)보다 이른 구간
ENDED = STARTED + timedelta(seconds=100)
S = 1_000_000_000


def _span(span_id: str, start_ns: int, end_ns: int | None = None) -> dict:
    return {
        "traceId": "t" + span_id,
        "spanId": span_id,
        "name": "POST m",
        "kind": 2,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns if end_ns is not None else start_ns + 1000),
    }


def _export(groups: dict[str, list[dict]]) -> dict:
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": service}}]},
                "scopeSpans": [{"scope": {"name": "io.opentelemetry"}, "spans": spans}],
            }
            for service, spans in groups.items()
        ]
    }


def _write_lines(path: Path, exports: list[dict]) -> None:
    path.write_text("".join(json.dumps(e) + "\n" for e in exports), encoding="utf-8")


def _gz_span_ids(path: Path) -> list[str]:
    with gzip.open(path, "rt", encoding="utf-8") as file:
        return [
            span["spanId"]
            for line in file
            for resource in json.loads(line)["resourceSpans"]
            for scope in resource["scopeSpans"]
            for span in scope["spans"]
        ]


def test_window_for_run_adds_five_seconds_before_and_thirty_after() -> None:
    window = TraceWindow.for_run(STARTED, ENDED)

    assert window.start_ns == to_unix_nanos(STARTED) - 5 * S
    assert window.end_ns == to_unix_nanos(ENDED) + 30 * S
    assert window.contains(window.start_ns) and window.contains(window.end_ns)
    assert not window.contains(window.start_ns - 1) and not window.contains(window.end_ns + 1)


def test_filter_export_keeps_in_window_spans_and_drops_empty_resource_spans() -> None:
    window = TraceWindow(100, 200)
    export = _export(
        {"chat-api": [_span("a", 99), _span("b", 100), _span("c", 200)], "usage-service": [_span("d", 201)]}
    )

    filtered = filter_export(export, window)

    assert filtered is not None
    (resource,) = filtered["resourceSpans"]
    assert resource["resource"] == export["resourceSpans"][0]["resource"]
    assert resource["scopeSpans"][0]["scope"] == {"name": "io.opentelemetry"}
    assert [s["spanId"] for s in resource["scopeSpans"][0]["spans"]] == ["b", "c"]
    assert filter_export(_export({"chat-api": [_span("x", 300)]}), window) is None


def test_extract_writes_only_window_spans_across_rotated_and_active_files(tmp_path: Path) -> None:
    window = TraceWindow.for_run(STARTED, ENDED)
    inside, before, after = to_unix_nanos(STARTED), window.start_ns - 1, window.end_ns + 1
    _write_lines(
        tmp_path / "traces-2026-11-28T00-59-00.000.jsonl",
        [_export({"chat-api": [_span("old", before)]}), _export({"chat-api": [_span("r1", inside)]})],
    )
    whole_line = _export({"llm-gateway": [_span("w1", inside + 1), _span("w2", inside + 2)]})
    _write_lines(
        tmp_path / "traces.jsonl",
        [whole_line, _export({"chat-api": [_span("m1", window.end_ns), _span("late", after)]})],
    )
    destination = tmp_path / "run" / TRACE_FILE_NAME
    destination.parent.mkdir()

    sources = collector_trace_files(tmp_path)
    result = extract_run_traces(sources, window, destination)

    assert [p.name for p in sources] == ["traces-2026-11-28T00-59-00.000.jsonl", "traces.jsonl"]
    assert _gz_span_ids(destination) == ["r1", "w1", "w2", "m1"]
    assert (result.spans, result.lines, result.files_scanned) == (4, 3, 2)
    assert result.bytes_written == destination.stat().st_size
    with gzip.open(destination, "rt", encoding="utf-8") as file:
        lines = file.read().splitlines()
    assert json.loads(lines[1]) == whole_line  # 모든 span이 구간 안인 줄은 원문 유지
    assert not destination.with_name(TRACE_FILE_NAME + ".tmp").exists()


def test_extract_skips_files_last_written_before_window(tmp_path: Path) -> None:
    window = TraceWindow.for_run(STARTED, ENDED)
    rotated = tmp_path / "traces-2026-11-27T00-00-00.000.jsonl"
    _write_lines(rotated, [_export({"chat-api": [_span("in", to_unix_nanos(STARTED))]})])
    stale = window.start_ns - 60 * S
    os.utime(rotated, ns=(stale, stale))
    _write_lines(tmp_path / "traces.jsonl", [_export({"chat-api": [_span("a", to_unix_nanos(STARTED))]})])

    result = extract_run_traces(collector_trace_files(tmp_path), window, tmp_path / TRACE_FILE_NAME)

    assert result.files_scanned == 1
    assert _gz_span_ids(tmp_path / TRACE_FILE_NAME) == ["a"]


def test_load_spans_reads_gzip_and_window_filtered_global_file_identically(tmp_path: Path) -> None:
    window = TraceWindow(100, 200)
    global_file = tmp_path / "traces.jsonl"
    _write_lines(
        global_file,
        [
            _export({"chat-api": [_span("a", 50), _span("b", 150)]}),
            _export({"usage-service": [_span("c", 180)]}),
        ],
    )
    extract_run_traces([global_file], window, tmp_path / TRACE_FILE_NAME)

    from_gzip = load_spans(tmp_path / TRACE_FILE_NAME)
    from_global = load_spans(global_file, window)

    assert [s.span_id for s in from_gzip] == [s.span_id for s in from_global] == ["b", "c"]
    assert [s.service for s in from_gzip] == ["chat-api", "usage-service"]
    assert len(load_spans(global_file)) == 3


def test_latest_end_ns_reads_tail_and_returns_none_without_file(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    _write_lines(path, [_export({"a": [_span("1", 10, 500)]}), _export({"a": [_span("2", 20, 900)]})])

    assert latest_end_ns(path) == 900
    assert latest_end_ns(tmp_path / "missing.jsonl") is None


def test_wait_for_flush_returns_when_span_ending_after_run_end_is_written(tmp_path: Path) -> None:
    _write_lines(tmp_path / "traces.jsonl", [_export({"a": [_span("1", 0, to_unix_nanos(ENDED) + 1)]})])

    flushed, waited = asyncio.run(wait_for_flush(tmp_path, ENDED, timeout_seconds=5, poll_seconds=0.01))

    assert flushed and waited < 1


def test_wait_for_flush_gives_up_after_timeout(tmp_path: Path) -> None:
    _write_lines(tmp_path / "traces.jsonl", [_export({"a": [_span("1", 0, to_unix_nanos(ENDED) - 1)]})])

    flushed, _ = asyncio.run(wait_for_flush(tmp_path, ENDED, timeout_seconds=0.05, poll_seconds=0.01))

    assert not flushed


def test_run_trace_collector_extracts_run_window(tmp_path: Path) -> None:
    traces_dir, run_dir = tmp_path / "otel", tmp_path / "run"
    traces_dir.mkdir()
    run_dir.mkdir()
    _write_lines(
        traces_dir / "traces.jsonl",
        [
            _export(
                {"chat-api": [_span("in", to_unix_nanos(STARTED), to_unix_nanos(ENDED) + 1), _span("x", 1)]}
            )
        ],
    )
    collector = RunTraceCollector(traces_dir, run_dir, flush_timeout_seconds=1, flush_poll_seconds=0.01)

    result = asyncio.run(collector.finalize(STARTED, ENDED))

    assert result["spans"] == 1 and result["flush_observed"] is True
    assert _gz_span_ids(run_dir / TRACE_FILE_NAME) == ["in"]


def test_run_trace_collector_reports_missing_collector_output(tmp_path: Path) -> None:
    result = asyncio.run(RunTraceCollector(tmp_path / "none", tmp_path).finalize(STARTED, ENDED))

    assert "error" in result and not (tmp_path / TRACE_FILE_NAME).exists()


def _ground_truth(root: Path, run_id: str) -> None:
    path = root / "evaluation/ground-truth" / f"{run_id}.json"
    path.parent.mkdir(parents=True)
    phases = [{"phase": "baseline", "start_offset_seconds": 0, "duration_seconds": 100}]
    document = {"started_at": STARTED.isoformat(), "ended_at": ENDED.isoformat(), "phases": phases}
    path.write_text(json.dumps(document), encoding="utf-8")


def _edge(span_id: str, start_ns: int) -> dict:
    return {
        **_span(span_id, start_ns),
        "attributes": [{"key": "http.response.status_code", "value": {"intValue": 201}}],
    }


def test_summarize_run_traces_prefers_run_file_and_falls_back_to_global(tmp_path: Path) -> None:
    run_id = "r-20261128-0001"
    _ground_truth(tmp_path, run_id)
    start = to_unix_nanos(STARTED)
    global_file = tmp_path / "traces.jsonl"
    _write_lines(global_file, [_export({"chat-api": [_edge("g1", start + S), _edge("g2", start + 2 * S)]})])

    fallback = summarize_run_traces(run_id, tmp_path, global_file)
    assert summarize_run_traces(run_id, tmp_path) is None
    run_dir = tmp_path / "experiments/runs" / run_id
    run_dir.mkdir(parents=True)
    _write_lines(tmp_path / "one.jsonl", [_export({"chat-api": [_edge("r1", start + S)]})])
    extract_run_traces(
        [tmp_path / "one.jsonl"], TraceWindow.for_run(STARTED, ENDED), run_dir / TRACE_FILE_NAME
    )
    preferred = summarize_run_traces(run_id, tmp_path, global_file)

    assert fallback is not None and fallback.source == str(global_file)
    assert fallback.phases[0].edge_traces == 2
    assert preferred is not None and preferred.source == str(run_dir / TRACE_FILE_NAME)
    assert preferred.phases[0].edge_traces == 1
