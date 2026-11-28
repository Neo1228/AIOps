"""traces.jsonl(OTel Collector file exporter, OTLP JSON 한 줄 = 내보내기 1회)의 span 트리와 서비스 경유 순서 출력.

파서·트리 구성: `aiops_experiments.analysis.traces` (이 파일은 출력·선택 CLI). 표준 라이브러리 전용, 패키지 미설치 시 `experiments/src`를 경로에 추가. 근거: ADR-0005(trace 저장 L0), ADR-0011, docs/guides/observability.md.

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
import sys
from pathlib import Path

try:
    from aiops_experiments.analysis.traces import (
        Span,
        SpanTree,
        build_tree,
        group_by_trace,
        linked_traces,
        read_spans,
        service_path,
    )
except ModuleNotFoundError:  # 패키지 미설치: `python3 experiments/tools/trace_check.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from aiops_experiments.analysis.traces import (
        Span,
        SpanTree,
        build_tree,
        group_by_trace,
        linked_traces,
        read_spans,
        service_path,
    )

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


def render(tree: SpanTree, origin_ns: int) -> list[str]:
    orphan_ids = {span.span_id for span in tree.orphans}
    lines: list[str] = []

    def visit(span: Span, depth: int) -> None:
        shown = " ".join(
            f"{key}={span.attributes[key]}"
            for key in SHOWN_ATTRIBUTES
            if span.attributes.get(key) is not None
        )
        marks = []
        if span.span_id in orphan_ids:
            marks.append(f"PARENT_MISSING({span.parent_id})")
        if span.error:
            marks.append("STATUS_ERROR")
        for trace_id, span_id in span.links:
            marks.append(f"LINK->{trace_id}/{span_id}")
        offset_ms = (span.start_ns - origin_ns) / 1_000_000
        lines.append(
            f"{'  ' * depth}[{span.service}] {span.kind_name} {span.name} "
            f"(+{offset_ms:.1f}ms, {span.duration_ms:.1f}ms)"
            + (f" {shown}" if shown else "")
            + (f" {' '.join(marks)}" if marks else "")
        )
        for child in tree.children.get(span.span_id, []):
            visit(child, depth + 1)

    for root in tree.roots:
        visit(root, 0)
    return lines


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
        or any(not span.parent_id and span.name == args.latest_root for span in spans)
    ]
    return [max(candidates)[1]] if candidates else []


def summary_lines(traces: dict[str, list[Span]]) -> list[str]:
    rows = []
    for trace_id, spans in traces.items():
        roots = [span for span in spans if not span.parent_id] or spans
        root = min(roots, key=lambda item: item.start_ns)
        rows.append((root.start_ns, trace_id, root, spans))
    return [
        f"{trace_id} spans={len(spans)} root=[{root.service}] {root.name} "
        f"services={' -> '.join(service_path(spans))}"
        for _, trace_id, root, spans in sorted(rows, key=lambda row: row[:2])
    ]


def _warn_bad_line(path: Path, number: int, error: Exception) -> None:
    print(f"{path}:{number}: JSON 해석 실패: {error}", file=sys.stderr)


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

    traces = group_by_trace(read_spans(args.files, _warn_bad_line))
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
        tree = build_tree(spans)
        missing += len(tree.orphans)
        origin = min(span.start_ns for span in spans)
        print(f"trace {trace_id} spans={len(spans)} parent_missing={len(tree.orphans)}")
        print(f"services: {' -> '.join(service_path(spans))}")
        print("\n".join(render(tree, origin)))
        print()
    return 1 if args.strict and missing else 0


if __name__ == "__main__":
    sys.exit(main())
