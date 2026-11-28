"""실행 구간 trace 근거 요약 (평가 영역 도구).

실행별 trace(`experiments/runs/<run_id>/traces.jsonl.gz`, ADR-0014) 우선, 없으면 OTel Collector file exporter
전역 출력(`infra/otel/output/traces.jsonl`, 실행 구간 span만 스트리밍 선택)에서 (OTLP JSON 한 줄 = 내보내기 1회)
실행의 특정 단계(정답 파일 기준 시간 구간)에 시작한 엣지 요청 trace를 골라,
엣지 오류 응답 trace마다 가장 깊은 오류 span의 서비스·이름을 집계한다.
정답 파일의 단계 시각을 사용하므로 평가 도구 전용 (AGENTS.md R4).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from aiops_experiments.artifact_files import open_text
from aiops_experiments.run_traces import TRACE_FILE_NAME, TraceWindow, window_lines

STATUS_CODE_ERROR = 2
EDGE_SERVICE = "chat-api"
SPAN_KIND_SERVER = 2


@dataclass(frozen=True)
class Span:
    trace_id: str
    span_id: str
    parent_id: str
    service: str
    name: str
    kind: int
    start_ns: int
    end_ns: int
    error: bool
    attributes: dict[str, Any]

    @property
    def duration_ms(self) -> float:
        return (self.end_ns - self.start_ns) / 1_000_000


def _attribute_value(raw: dict[str, Any]) -> Any:
    value = raw.get("value", {})
    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value:
            return value[key]
    return None


def _spans_of(export: dict[str, Any]) -> Iterator[Span]:
    for resource_spans in export.get("resourceSpans", []):
        resource = {a["key"]: _attribute_value(a) for a in resource_spans["resource"].get("attributes", [])}
        service = str(resource.get("service.name", "unknown"))
        for scope in resource_spans.get("scopeSpans", []):
            for raw in scope.get("spans", []):
                yield Span(
                    trace_id=raw["traceId"],
                    span_id=raw["spanId"],
                    parent_id=raw.get("parentSpanId", ""),
                    service=service,
                    name=raw["name"],
                    kind=int(raw.get("kind", 0)),
                    start_ns=int(raw["startTimeUnixNano"]),
                    end_ns=int(raw["endTimeUnixNano"]),
                    error=raw.get("status", {}).get("code") == STATUS_CODE_ERROR,
                    attributes={a["key"]: _attribute_value(a) for a in raw.get("attributes", [])},
                )


def load_spans(path: Path, window: TraceWindow | None = None) -> list[Span]:
    """`.jsonl`·`.jsonl.gz` 모두 허용. `window` 지정 시 시작 시각이 구간 안인 span만(줄 단위 스트리밍)."""
    spans: list[Span] = []
    if window is not None:
        for line, _ in window_lines([path], window):
            spans.extend(_spans_of(json.loads(line)))
        return spans
    with open_text(path) as file:
        for line in file:
            if line.strip():
                spans.extend(_spans_of(json.loads(line)))
    return spans


def _depths(trace: list[Span]) -> dict[str, int]:
    by_id = {s.span_id: s for s in trace}
    depths: dict[str, int] = {}

    def depth(span: Span) -> int:
        if span.span_id in depths:
            return depths[span.span_id]
        parent = by_id.get(span.parent_id)
        depths[span.span_id] = 0 if parent is None else depth(parent) + 1
        return depths[span.span_id]

    for span in trace:
        depth(span)
    return depths


def edge_root(trace: list[Span]) -> Span | None:
    roots = [s for s in trace if s.service == EDGE_SERVICE and s.kind == SPAN_KIND_SERVER]
    return min(roots, key=lambda s: s.start_ns) if roots else None


def deepest_error(trace: list[Span]) -> Span | None:
    errors = [s for s in trace if s.error and s.service != EDGE_SERVICE]
    if not errors:
        return None
    depths = _depths(trace)
    return max(errors, key=lambda s: (depths[s.span_id], s.duration_ms))


@dataclass
class PhaseTraceSummary:
    phase: str
    edge_traces: int
    edge_status: dict[str, int]
    deepest_error_location: dict[str, int]
    examples: dict[str, str]


def summarize_phase_traces(spans: list[Span], phase: str, start_ns: int, end_ns: int) -> PhaseTraceSummary:
    traces: dict[str, list[Span]] = defaultdict(list)
    for span in spans:
        traces[span.trace_id].append(span)
    status: Counter[str] = Counter()
    locations: Counter[str] = Counter()
    examples: dict[str, str] = {}
    edge_count = 0
    for trace_id, trace in traces.items():
        root = edge_root(trace)
        if root is None or not (start_ns <= root.start_ns < end_ns):
            continue
        edge_count += 1
        code = str(root.attributes.get("http.response.status_code", "unknown"))
        status[code] += 1
        if not code.startswith("5"):
            continue
        cause = deepest_error(trace)
        key = f"{cause.service} | {cause.name}" if cause else "오류 span 없음"
        locations[key] += 1
        examples.setdefault(key, trace_id)
    return PhaseTraceSummary(phase, edge_count, dict(status), dict(locations), examples)


@dataclass
class RunTraceSummary:
    source: str
    phases: list[PhaseTraceSummary]


def summarize_run_traces(run_id: str, root: Path, traces_path: Path | None = None) -> RunTraceSummary | None:
    """실행별 `traces.jsonl.gz` 우선, 없으면 `traces_path`(전역 파일)의 실행 구간 span. 둘 다 없으면 None."""
    ground_truth = json.loads(
        (root / "evaluation/ground-truth" / f"{run_id}.json").read_text(encoding="utf-8")
    )
    started_at = datetime.fromisoformat(ground_truth["started_at"])
    run_traces = root / "experiments/runs" / run_id / TRACE_FILE_NAME
    if run_traces.is_file():
        source, spans = run_traces, load_spans(run_traces)
    elif traces_path is not None:
        ended_at = ground_truth.get("ended_at")
        window = TraceWindow.for_run(started_at, datetime.fromisoformat(ended_at)) if ended_at else None
        source, spans = traces_path, load_spans(traces_path, window)
    else:
        return None
    started_ns = int(started_at.timestamp() * 1_000_000_000)
    summaries = []
    for phase in ground_truth["phases"]:
        start = started_ns + int(float(phase["start_offset_seconds"]) * 1_000_000_000)
        end = start + int(float(phase["duration_seconds"]) * 1_000_000_000)
        summaries.append(summarize_phase_traces(spans, phase["phase"], start, end))
    return RunTraceSummary(str(source), summaries)
