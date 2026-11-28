"""traces.jsonl(OTel Collector file exporter, OTLP JSON 한 줄 = 내보내기 1회)의 span 트리와 서비스 경유 순서 출력.

표준 라이브러리 전용. 근거: ADR-0005(trace 저장 L0), ADR-0011, docs/guides/observability.md.

사용 예:
    python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --list
    python3 experiments/tools/trace_check.py experiments/runs/<run_id>/traces.jsonl.gz --list
    python3 experiments/tools/trace_check.py infra/otel/output/traces.jsonl --trace-id <32자 hex>
    python3 experiments/tools/trace_check.py traces.jsonl --attr gen_ai.conversation.id=<id> --follow-links
    python3 experiments/tools/trace_check.py traces.jsonl --latest-root "POST /v1/conversations/{conversation_id}/messages"

종료 코드: 0 = 부모 링크 누락 0건, 1 = 누락 존재(--strict), 2 = 대상 trace 없음.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

KIND_NAMES = {
    0: "UNSPECIFIED",
    1: "INTERNAL",
    2: "SERVER",
    3: "CLIENT",
    4: "PRODUCER",
    5: "CONSUMER",
}
# 트리 줄에 함께 출력하는 속성 (값이 있을 때만)
SHOWN_ATTRIBUTES = (
    "gen_ai.operation.name",
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.tool.name",
    "server.service.name",
    "http.response.status_code",
    "messaging.destination.name",
    "error.type",
)


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str
    name: str
    kind: str
    service: str
    start_ns: int
    end_ns: int
    attributes: dict[str, object]
    links: list[tuple[str, str]]
    status: str
    children: list[Span] = field(default_factory=list)

    @property
    def duration_ms(self) -> float:
        return (self.end_ns - self.start_ns) / 1_000_000


def _value(raw: dict) -> object:
    """OTLP AnyValue → 파이썬 값."""
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in raw:
            return raw[key]
    if "intValue" in raw:
        return int(raw["intValue"])
    if "arrayValue" in raw:
        return [_value(item) for item in raw["arrayValue"].get("values", [])]
    return None


def _attributes(items: Iterable[dict]) -> dict[str, object]:
    return {item["key"]: _value(item.get("value", {})) for item in items}


def _kind(raw: object) -> str:
    if isinstance(raw, int):
        return KIND_NAMES.get(raw, str(raw))
    text = str(raw)
    return text.removeprefix("SPAN_KIND_") if text else "UNSPECIFIED"


def read_spans(paths: Iterable[Path]) -> Iterator[Span]:
    """jsonl 파일들의 span 전부. 해석 불가 줄은 표준 오류로 알리고 건너뜀."""
    for path in paths:
        opener = gzip.open if path.suffix == ".gz" else open  # 실행별 traces.jsonl.gz (ADR-0014)
        with opener(path, "rt", encoding="utf-8") as lines:
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                try:
                    batch = json.loads(line)
                except json.JSONDecodeError as error:
                    print(f"{path}:{number}: JSON 해석 실패: {error}", file=sys.stderr)
                    continue
                yield from _batch_spans(batch)


def _batch_spans(batch: dict) -> Iterator[Span]:
    for resource_spans in batch.get("resourceSpans", []):
        resource = _attributes(resource_spans.get("resource", {}).get("attributes", []))
        service = str(resource.get("service.name", "unknown"))
        for scope_spans in resource_spans.get("scopeSpans", []):
            for raw in scope_spans.get("spans", []):
                yield Span(
                    trace_id=raw.get("traceId", ""),
                    span_id=raw.get("spanId", ""),
                    parent_span_id=raw.get("parentSpanId", ""),
                    name=raw.get("name", ""),
                    kind=_kind(raw.get("kind", 0)),
                    service=service,
                    start_ns=int(raw.get("startTimeUnixNano", 0)),
                    end_ns=int(raw.get("endTimeUnixNano", 0)),
                    attributes=_attributes(raw.get("attributes", [])),
                    links=[
                        (link.get("traceId", ""), link.get("spanId", "")) for link in raw.get("links", [])
                    ],
                    status=str(raw.get("status", {}).get("code", "")).removeprefix("STATUS_CODE_"),
                )


def group_by_trace(spans: Iterable[Span]) -> dict[str, list[Span]]:
    traces: dict[str, list[Span]] = defaultdict(list)
    for span in spans:
        traces[span.trace_id].append(span)
    return traces


def build_tree(spans: list[Span]) -> tuple[list[Span], list[Span]]:
    """(루트 목록, 부모 누락 span 목록). 부모 누락 span도 루트로 출력해 트리에서 빠지지 않게 함."""
    by_id = {span.span_id: span for span in spans}
    roots: list[Span] = []
    orphans: list[Span] = []
    for span in sorted(spans, key=lambda item: item.start_ns):
        if not span.parent_span_id:
            roots.append(span)
        elif span.parent_span_id in by_id:
            by_id[span.parent_span_id].children.append(span)
        else:
            orphans.append(span)
            roots.append(span)
    return roots, orphans


def service_path(spans: list[Span]) -> list[str]:
    """서비스 첫 등장 순서 (span 시작 시각 기준)."""
    path: list[str] = []
    for span in sorted(spans, key=lambda item: item.start_ns):
        if span.service not in path:
            path.append(span.service)
    return path


def render(roots: list[Span], orphan_ids: set[str], origin_ns: int) -> list[str]:
    lines: list[str] = []

    def visit(span: Span, depth: int) -> None:
        shown = " ".join(
            f"{key}={span.attributes[key]}"
            for key in SHOWN_ATTRIBUTES
            if span.attributes.get(key) is not None
        )
        marks = []
        if span.span_id in orphan_ids:
            marks.append(f"PARENT_MISSING({span.parent_span_id})")
        if span.status == "ERROR":
            marks.append("STATUS_ERROR")
        for trace_id, span_id in span.links:
            marks.append(f"LINK->{trace_id}/{span_id}")
        offset_ms = (span.start_ns - origin_ns) / 1_000_000
        lines.append(
            f"{'  ' * depth}[{span.service}] {span.kind} {span.name} "
            f"(+{offset_ms:.1f}ms, {span.duration_ms:.1f}ms)"
            + (f" {shown}" if shown else "")
            + (f" {' '.join(marks)}" if marks else "")
        )
        for child in span.children:
            visit(child, depth + 1)

    for root in roots:
        visit(root, 0)
    return lines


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


def select_traces(traces: dict[str, list[Span]], args: argparse.Namespace) -> list[str]:
    if args.trace_id:
        return [args.trace_id] if args.trace_id in traces else []
    if args.attr:
        key, _, expected = args.attr.partition("=")
        return [
            trace_id
            for trace_id, spans in traces.items()
            if any(str(span.attributes.get(key)) == expected for span in spans)
        ]
    candidates = [
        (min(span.start_ns for span in spans), trace_id)
        for trace_id, spans in traces.items()
        if args.latest_root is None
        or any(not span.parent_span_id and span.name == args.latest_root for span in spans)
    ]
    return [max(candidates)[1]] if candidates else []


def summary_lines(traces: dict[str, list[Span]]) -> list[str]:
    rows = []
    for trace_id, spans in traces.items():
        roots = [span for span in spans if not span.parent_span_id] or spans
        root = min(roots, key=lambda item: item.start_ns)
        rows.append((root.start_ns, trace_id, root, spans))
    lines = []
    for _, trace_id, root, spans in sorted(rows):
        lines.append(
            f"{trace_id} spans={len(spans)} root=[{root.service}] {root.name} "
            f"services={' -> '.join(service_path(spans))}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        help="traces.jsonl 또는 실행별 traces.jsonl.gz 경로 (회전 파일 여러 개 가능)",
    )
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--list", action="store_true", help="trace별 요약 한 줄 (시작 시각 순)")
    target.add_argument("--trace-id", help="출력할 trace ID")
    target.add_argument("--attr", help="이 속성 값을 가진 span이 있는 trace 전부 (key=value)")
    target.add_argument("--latest-root", help="이 이름의 루트 span을 가진 trace 중 가장 최근 것")
    parser.add_argument("--follow-links", action="store_true", help="span 링크로 이어진 trace까지 함께 출력")
    parser.add_argument("--strict", action="store_true", help="부모 링크 누락 span이 있으면 종료 코드 1")
    args = parser.parse_args(argv)

    traces = group_by_trace(read_spans(args.files))
    if args.list:
        print("\n".join(summary_lines(traces)))
        return 0
    selected = set(select_traces(traces, args))
    if not selected:
        print("대상 trace 없음", file=sys.stderr)
        return 2
    if args.follow_links:
        selected = linked_traces(selected, traces)

    missing = 0
    for trace_id in sorted(selected, key=lambda item: min(span.start_ns for span in traces[item])):
        spans = traces[trace_id]
        roots, orphans = build_tree(spans)
        missing += len(orphans)
        origin = min(span.start_ns for span in spans)
        print(f"trace {trace_id} spans={len(spans)} parent_missing={len(orphans)}")
        print(f"services: {' -> '.join(service_path(spans))}")
        print("\n".join(render(roots, {span.span_id for span in orphans}, origin)))
        print()
    return 1 if args.strict and missing else 0


if __name__ == "__main__":
    sys.exit(main())
