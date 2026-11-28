"""trace 1개에서 원인 후보 선택 (P2-01). 서비스·연산 이름 하드코딩 없는 일반 규칙 (AGENTS.md R4·R5).

| 단계 | 규칙 |
| --- | --- |
| 엣지 응답 연결 | 요청 ID가 trace에 없는 엣지 응답 기록: 시작 시각 차 `EDGE_MATCH_TOLERANCE_MS` 이내·같은 상태 코드의 부모 없는 SERVER span. 최근접 2개 차이 `EDGE_MATCH_AMBIGUITY_MS` 미만이면 모호 |
| 부모 복원 | 부모 span이 trace에 없는 span(내보내기 누락): 시작 시각을 포함하는 가장 깊은 span 아래로 재연결 |
| 엣지 | 부모 없는 span 중 가장 이른 시작 (요청 진입점) |
| 오류 span | OTLP status ERROR(2) 또는 HTTP 응답 상태 ≥ 500 |
| 선택 | 엣지 하위 오류 span 중 가장 깊은 span (동률: 긴 지속 시간, 이른 시작). 오류 span 없으면 엣지 |
| 지연 하강 | 선택 span의 자식 중 지속 시간 최대 자식이 부모 지속 시간의 `LATENCY_SHARE` 이상이면 그 자식으로 하강 반복 (timeout은 호출 측 오류, 원인은 느린 피호출 측) |
| 피호출 측 귀속 | 최종 span이 자식 없는 CLIENT·PRODUCER span이면 서비스 = 피호출 측(`server.service.name`·`peer.service`·`server.address`) |
| 오류 유형 | 선택한 오류 span 기준 `timeout`(상태 408·504, 이름·메시지·예외의 timeout) → 예외 클래스 단순 이름 → `http_<code>` → `error`. 오류 span 없으면 `latency` |
| 연산 | `http.route` → CLIENT URL 경로 → `rpc.service/rpc.method` → `db.query.summary` → `gen_ai.operation.name` → `messaging.operation.name` → 같은 서비스 조상 연산 → span 이름 |
"""

import bisect
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from urllib.parse import urlsplit

from incident_intelligence.evidence.domain.evidence import RootCauseCandidate, SpanStep

LATENCY_SHARE = 0.5
# 부하 결과 ↔ trace 루트 SERVER span 연결: 시작 시각 차 허용 범위, 최근접 2개 차이가 이보다 작으면 모호
EDGE_MATCH_TOLERANCE_MS = 50.0
EDGE_MATCH_AMBIGUITY_MS = 5.0
STATUS_CODE_ERROR = 2  # OTLP Status.StatusCode.STATUS_CODE_ERROR
TIMEOUT_STATUSES = frozenset({408, 504})
TIMEOUT_PATTERN = re.compile(r"time[d_ ]?out", re.IGNORECASE)
NUMERIC = re.compile(r"^\d+$")
# URL 경로의 가변 구간: UUID, 숫자, 숫자 포함 16진 8자 이상
VARIABLE_SEGMENT = re.compile(
    r"^(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\d+|"
    r"(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{8,})$"
)
PEER_ATTRIBUTES = ("server.service.name", "peer.service", "server.address", "net.peer.name")


class SpanKind(IntEnum):
    """OTLP SpanKind."""

    UNSPECIFIED = 0
    INTERNAL = 1
    SERVER = 2
    CLIENT = 3
    PRODUCER = 4
    CONSUMER = 5


@dataclass(frozen=True)
class Span:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    name: str
    kind: int
    start_ns: int
    end_ns: int
    status_code: int = 0
    status_message: str = ""
    attributes: Mapping[str, str] = field(default_factory=dict)
    exception_types: tuple[str, ...] = ()

    @property
    def duration_ns(self) -> int:
        return max(0, self.end_ns - self.start_ns)

    @property
    def http_status(self) -> int | None:
        value = self.attributes.get("http.response.status_code") or self.attributes.get("http.status_code")
        return int(value) if value is not None and NUMERIC.match(value) else None

    @property
    def is_error(self) -> bool:
        status = self.http_status
        return self.status_code == STATUS_CODE_ERROR or (status is not None and status >= 500)

    def step(self) -> SpanStep:
        return SpanStep(
            self.span_id, self.service, self.name, round(self.duration_ns / 1e6, 3), self.is_error
        )


@dataclass(frozen=True)
class TraceFinding:
    candidate: RootCauseCandidate
    path: tuple[SpanStep, ...]  # 엣지 → 원인 후보
    reattached_spans: int


@dataclass(frozen=True)
class EdgeMatch:
    trace_id: str | None
    reason: str | None  # 연결 실패 사유


class TraceIndex:
    """실행 1개의 trace 전체: trace_id별 span, 시작 시각 순 진입 SERVER span(부모 없는 span)."""

    def __init__(self, spans: Iterable[Span]) -> None:
        self._by_trace: dict[str, list[Span]] = defaultdict(list)
        entries: list[Span] = []
        for span in spans:
            self._by_trace[span.trace_id].append(span)
            if not span.parent_span_id and span.kind == SpanKind.SERVER:
                entries.append(span)
        self._entries = sorted(entries, key=lambda span: (span.start_ns, span.span_id))
        self._entry_starts = [span.start_ns for span in self._entries]

    @property
    def trace_count(self) -> int:
        return len(self._by_trace)

    def spans_of(self, trace_id: str) -> list[Span]:
        return self._by_trace.get(trace_id, [])

    def match_edge(self, observed_at: datetime, http_status: int | None) -> EdgeMatch:
        """엣지 응답 기록(시각·상태 코드) ↔ 진입 SERVER span. 요청 ID가 trace에 없어 시각으로 연결."""
        observed_ns = int(observed_at.timestamp() * 1e9)
        tolerance = int(EDGE_MATCH_TOLERANCE_MS * 1e6)
        low = bisect.bisect_left(self._entry_starts, observed_ns - tolerance)
        high = bisect.bisect_right(self._entry_starts, observed_ns + tolerance)
        near = [
            span for span in self._entries[low:high] if http_status is None or span.http_status == http_status
        ]
        if not near:
            return EdgeMatch(None, "edge_span_unmatched")
        near.sort(key=lambda span: abs(span.start_ns - observed_ns))
        if len(near) > 1:
            gap = abs(near[1].start_ns - observed_ns) - abs(near[0].start_ns - observed_ns)
            if gap < EDGE_MATCH_AMBIGUITY_MS * 1e6:
                return EdgeMatch(None, "edge_span_ambiguous")
        return EdgeMatch(near[0].trace_id, None)


def find_root_cause(spans: Sequence[Span]) -> TraceFinding | None:
    """trace의 span 전체 → 원인 후보. span 없으면 None."""
    if not spans:
        return None
    tree = _TraceTree(spans)
    entries = [span for span in tree.roots if not span.parent_span_id] or tree.roots
    edge = min(entries, key=lambda span: (span.start_ns, span.span_id))
    subtree = tree.descendants(edge)
    errors = [span for span in subtree if span.is_error]
    chosen = (
        max(errors, key=lambda span: (tree.depth[span.span_id], span.duration_ns, -span.start_ns))
        if errors
        else edge
    )
    error_type = error_type_of(chosen) if chosen.is_error else "latency"
    current = chosen
    while True:
        children = tree.children[current.span_id]
        if not children:
            break
        slowest = max(children, key=lambda span: (span.duration_ns, -span.start_ns))
        if slowest.duration_ns < LATENCY_SHARE * current.duration_ns or current.duration_ns == 0:
            break
        current = slowest
    path = tuple(span.step() for span in tree.path(edge, current))
    service, operation = _attribution(current, tree)
    return TraceFinding(RootCauseCandidate(service, operation, error_type), path, tree.reattached)


def error_type_of(span: Span) -> str:
    texts = [span.status_message, span.attributes.get("error.type", ""), *span.exception_types]
    if span.http_status in TIMEOUT_STATUSES or any(TIMEOUT_PATTERN.search(text) for text in texts):
        return "timeout"
    for text in (span.attributes.get("error.type", ""), *span.exception_types):
        if text and not NUMERIC.match(text):
            return text.rsplit(".", 1)[-1]
    if span.http_status is not None and span.http_status >= 400:
        return f"http_{span.http_status}"
    error_type = span.attributes.get("error.type", "")
    if NUMERIC.match(error_type):
        return f"http_{error_type}"
    return "error"


def operation_of(span: Span) -> str | None:
    """span 자체 속성의 정규화 연산. 연산 속성이 없으면 None."""
    attributes = span.attributes
    method = attributes.get("http.request.method") or attributes.get("http.method")
    route = attributes.get("http.route")
    if route:
        return f"{method} {route}" if method else route
    url = attributes.get("url.full") or attributes.get("http.url")
    if url and span.kind in (SpanKind.CLIENT, SpanKind.PRODUCER):
        path = normalize_path(urlsplit(url).path)
        return f"{method} {path}" if method else path
    if attributes.get("rpc.service") and attributes.get("rpc.method"):
        return f"{attributes['rpc.service']}/{attributes['rpc.method']}"
    if attributes.get("db.query.summary"):
        return attributes["db.query.summary"]
    if attributes.get("db.operation.name"):
        return " ".join(filter(None, (attributes["db.operation.name"], attributes.get("db.collection.name"))))
    if attributes.get("gen_ai.operation.name"):
        return attributes["gen_ai.operation.name"]
    if attributes.get("messaging.operation.name"):
        destination = attributes.get("messaging.destination.name", "")
        return f"{attributes['messaging.operation.name']} {destination}".strip()
    return None


def normalize_path(path: str) -> str:
    segments = ["{id}" if VARIABLE_SEGMENT.match(segment) else segment for segment in path.split("/")]
    return "/".join(segments) or "/"


def peer_service_of(span: Span) -> str | None:
    for name in PEER_ATTRIBUTES:
        value = span.attributes.get(name)
        if value:
            return value
    return None


def _attribution(span: Span, tree: "_TraceTree") -> tuple[str, str]:
    leaf_call = span.kind in (SpanKind.CLIENT, SpanKind.PRODUCER) and not tree.children[span.span_id]
    peer = peer_service_of(span) if leaf_call else None
    operation = operation_of(span)
    if operation is None:
        operation = next(
            (
                found
                for ancestor in tree.ancestors(span)
                if ancestor.service == span.service and (found := operation_of(ancestor)) is not None
            ),
            None,
        )
    return peer or span.service, operation or normalize_path(span.name)


class _TraceTree:
    """부모 누락 span 재연결 포함 trace 트리."""

    def __init__(self, spans: Iterable[Span]) -> None:
        unique: dict[str, Span] = {}
        for span in spans:
            unique.setdefault(span.span_id, span)
        self.spans = unique
        self.parent: dict[str, str] = {}
        self.children: dict[str, list[Span]] = defaultdict(list)
        self.depth: dict[str, int] = {}
        self.reattached = 0
        orphans: list[Span] = []
        top: list[Span] = []
        for span in unique.values():
            if span.parent_span_id and span.parent_span_id in unique and span.parent_span_id != span.span_id:
                self._link(span, unique[span.parent_span_id])
            elif span.parent_span_id:
                orphans.append(span)
            else:
                top.append(span)
        for root in top:
            self._assign_depth(root, 0)
        for orphan in sorted(orphans, key=lambda span: (span.start_ns, span.span_id)):
            host = self._host_of(orphan)
            if host is None:
                top.append(orphan)
                self._assign_depth(orphan, 0)
            else:
                self._link(orphan, host)
                self.reattached += 1
                self._assign_depth(orphan, self.depth[host.span_id] + 1)
        for span in unique.values():  # 부모 순환 등으로 깊이 미배정 span: 루트 취급
            if span.span_id not in self.depth:
                self.parent.pop(span.span_id, None)
                top.append(span)
                self._assign_depth(span, 0)
        self.roots = top

    def _link(self, child: Span, parent: Span) -> None:
        self.parent[child.span_id] = parent.span_id
        self.children[parent.span_id].append(child)

    def _assign_depth(self, root: Span, depth: int) -> None:
        stack = [(root, depth)]
        while stack:
            span, level = stack.pop()
            if span.span_id in self.depth:
                continue
            self.depth[span.span_id] = level
            stack.extend((child, level + 1) for child in self.children[span.span_id])

    def _host_of(self, orphan: Span) -> Span | None:
        hosts = [
            span
            for span_id, span in self.spans.items()
            if span_id in self.depth and span.start_ns <= orphan.start_ns <= span.end_ns
        ]
        if not hosts:
            return None
        return max(hosts, key=lambda span: (self.depth[span.span_id], span.start_ns, span.span_id))

    def descendants(self, root: Span) -> list[Span]:
        found: list[Span] = []
        stack = [root]
        while stack:
            span = stack.pop()
            found.append(span)
            stack.extend(self.children[span.span_id])
        return found

    def ancestors(self, span: Span) -> list[Span]:
        chain: list[Span] = []
        current = self.parent.get(span.span_id)
        while current is not None:
            chain.append(self.spans[current])
            current = self.parent.get(current)
        return chain

    def path(self, top: Span, bottom: Span) -> list[Span]:
        chain = [bottom]
        for ancestor in self.ancestors(bottom):
            chain.append(ancestor)
            if ancestor.span_id == top.span_id:
                break
        return list(reversed(chain))
