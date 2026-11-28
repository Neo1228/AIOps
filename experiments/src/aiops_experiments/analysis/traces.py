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
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aiops_experiments.artifact_files import open_text
from aiops_experiments.run_traces import TRACE_FILE_NAME, TraceWindow, window_lines
from aiops_experiments.timestamps import parse_timestamp

STATUS_CODE_ERROR = 2
EDGE_SERVICE = "chat-api"
SPAN_KIND_SERVER = 2
SPAN_KIND_NAMES = {
    0: "UNSPECIFIED",
    1: "INTERNAL",
    2: "SERVER",
    3: "CLIENT",
    4: "PRODUCER",
    5: "CONSUMER",
}
GROUND_TRUTH_DIR = Path("evaluation/ground-truth")

# 해석 불가 줄 처리: (경로, 줄 번호, 오류) → 호출자가 알림
BadLineHandler = Callable[[Path, int, json.JSONDecodeError], None]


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
    links: tuple[tuple[str, str], ...] = ()

    @property
    def duration_ms(self) -> float:
        return (self.end_ns - self.start_ns) / 1_000_000

    @property
    def kind_name(self) -> str:
        return SPAN_KIND_NAMES.get(self.kind, str(self.kind))


def _attribute_value(raw: dict[str, Any]) -> Any:
    """OTLP AnyValue → 파이썬 값. intValue는 JSON 문자열로 올 수 있어 정수로 변환."""
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in raw:
            return raw[key]
    if "intValue" in raw:
        return int(raw["intValue"])
    if "arrayValue" in raw:
        return [_attribute_value(item) for item in raw["arrayValue"].get("values", [])]
    return None


def _attributes(items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return {item["key"]: _attribute_value(item.get("value", {})) for item in items}


def _kind(raw: object) -> int:
    """정수 또는 `SPAN_KIND_SERVER` 형태 이름 → 정수."""
    if isinstance(raw, int):
        return raw
    name = str(raw).removeprefix("SPAN_KIND_")
    return next((code for code, label in SPAN_KIND_NAMES.items() if label == name), 0)


def _is_error(status: dict[str, Any]) -> bool:
    code = status.get("code")
    return code == STATUS_CODE_ERROR or code == "STATUS_CODE_ERROR"


def spans_of(export: dict[str, Any]) -> Iterator[Span]:
    for resource_spans in export.get("resourceSpans", []):
        resource = _attributes(resource_spans.get("resource", {}).get("attributes", []))
        service = str(resource.get("service.name", "unknown"))
        for scope in resource_spans.get("scopeSpans", []):
            for raw in scope.get("spans", []):
                yield Span(
                    trace_id=raw.get("traceId", ""),
                    span_id=raw.get("spanId", ""),
                    parent_id=raw.get("parentSpanId", ""),
                    service=service,
                    name=raw.get("name", ""),
                    kind=_kind(raw.get("kind", 0)),
                    start_ns=int(raw.get("startTimeUnixNano", 0)),
                    end_ns=int(raw.get("endTimeUnixNano", 0)),
                    error=_is_error(raw.get("status", {})),
                    attributes=_attributes(raw.get("attributes", [])),
                    links=tuple(
                        (link.get("traceId", ""), link.get("spanId", "")) for link in raw.get("links", [])
                    ),
                )


def read_spans(paths: Iterable[Path], on_bad_line: BadLineHandler | None = None) -> Iterator[Span]:
    """`.jsonl`·`.jsonl.gz` 파일들의 span 전부. `on_bad_line` 지정 시 해석 불가 줄은 알리고 건너뜀, 미지정 시 예외."""
    for path in paths:
        with open_text(path) as lines:
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                try:
                    export = json.loads(line)
                except json.JSONDecodeError as error:
                    if on_bad_line is None:
                        raise
                    on_bad_line(path, number, error)
                    continue
                yield from spans_of(export)


def load_spans(path: Path, window: TraceWindow | None = None) -> list[Span]:
    """`.jsonl`·`.jsonl.gz` 모두 허용. `window` 지정 시 시작 시각이 구간 안인 span만(줄 단위 스트리밍)."""
    if window is not None:
        return [span for line, _ in window_lines([path], window) for span in spans_of(json.loads(line))]
    return list(read_spans([path]))


def group_by_trace(spans: Iterable[Span]) -> dict[str, list[Span]]:
    traces: dict[str, list[Span]] = defaultdict(list)
    for span in spans:
        traces[span.trace_id].append(span)
    return traces


@dataclass(frozen=True)
class SpanTree:
    roots: list[Span]
    orphans: list[Span]  # 부모 누락 span. 트리에서 빠지지 않게 roots에도 포함
    children: dict[str, list[Span]]


def build_tree(spans: list[Span]) -> SpanTree:
    by_id = {span.span_id: span for span in spans}
    roots: list[Span] = []
    orphans: list[Span] = []
    children: dict[str, list[Span]] = defaultdict(list)
    for span in sorted(spans, key=lambda item: item.start_ns):
        if not span.parent_id:
            roots.append(span)
        elif span.parent_id in by_id:
            children[span.parent_id].append(span)
        else:
            orphans.append(span)
            roots.append(span)
    return SpanTree(roots, orphans, children)


def service_path(spans: list[Span]) -> list[str]:
    """서비스 첫 등장 순서 (span 시작 시각 기준)."""
    path: list[str] = []
    for span in sorted(spans, key=lambda item: item.start_ns):
        if span.service not in path:
            path.append(span.service)
    return path


def linked_traces(trace_ids: set[str], traces: dict[str, list[Span]]) -> set[str]:
    """링크로 이어진 trace 전부 (양방향). SQS 소비 span이 별도 trace로 기록되는 구성 대비."""
    found = set(trace_ids)
    changed = True
    while changed:
        changed = False
        for trace_id, spans in traces.items():
            if trace_id in found:
                targets = {link_trace for span in spans for link_trace, _ in span.links}
            else:
                targets = (
                    {trace_id} if any(link in found for span in spans for link, _ in span.links) else set()
                )
            new = (targets & traces.keys()) - found
            if new:
                found |= new
                changed = True
    return found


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


def summarize_run_traces(
    run_id: str, root: Path, traces_path: Path | None = None, ground_truth_dir: Path | None = None
) -> RunTraceSummary | None:
    """실행별 `traces.jsonl.gz` 우선, 없으면 `traces_path`(전역 파일)의 실행 구간 span. 둘 다 없으면 None.

    정답 파일: `ground_truth_dir`(기본 `<root>/evaluation/ground-truth`).
    """
    directory = ground_truth_dir if ground_truth_dir is not None else root / GROUND_TRUTH_DIR
    ground_truth = json.loads((directory / f"{run_id}.json").read_text(encoding="utf-8"))
    started_at = parse_timestamp(ground_truth["started_at"])
    run_traces = root / "experiments/runs" / run_id / TRACE_FILE_NAME
    if run_traces.is_file():
        source, spans = run_traces, load_spans(run_traces)
    elif traces_path is not None:
        ended_at = ground_truth.get("ended_at")
        window = TraceWindow.for_run(started_at, parse_timestamp(ended_at)) if ended_at else None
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
