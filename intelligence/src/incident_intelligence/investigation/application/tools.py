"""조회 도구와 Tool Executor (P4-02, PROJECT.md §16 Tool 권한: 명시적 Allowlist, 기본 Read-only).

| 도구 | 원본 | 근거 |
| --- | --- | --- |
| `logs.search` | 저장된 오류 Event (`event`, ingest 결과) | 서비스·오류 코드·메시지 묶음 (LOG) |
| `trace.span_path` | 실행 산출물 `traces.jsonl.gz` | a7 규칙 원인 귀속(TRACE), 엣지 → 원인 span 경로(SPAN) |
| `metrics.signals` | 실행 산출물 `metrics/` 스냅샷 | 구간별 지표 이상 신호 (METRIC). 클라이언트 timeout = 호출 측 증상(symptom) |
| `changes.candidates` | 저장된 변경 기록 (`change_event`) | b1 후보 변경 순위 (CHANGE) |

Tool Executor: 권한 목록 밖 도구·인자 스키마 위반 → REJECTED(미실행). 호출마다 시간 상한(스레드 대기), timeout·오류는
제한된 재시도(기본 시도 2회). 데이터 부재(ToolDataAbsentError) → NOT_FOUND, 재시도 없음.

Tool Hook: 호출 전(before)·결과 확정 후(after) 훅. REJECTED·TIMEOUT 포함 모든 실행 결과에 after 적용.
"""

import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol

from incident_intelligence.change_tracking.application.ports import ChangeRepository
from incident_intelligence.change_tracking.domain.ranking import (
    ChangeRankingMethod,
    candidate_window,
    rank_changes,
)
from incident_intelligence.evidence.application.ports import MetricSnapshotSource, TraceSource
from incident_intelligence.evidence.domain.metric import SIGNAL_RANK, MetricSignal, MetricTimeline, SignalKind
from incident_intelligence.evidence.domain.trace import TraceIndex, find_root_cause
from incident_intelligence.ingestion.application.ports import EventRepository
from incident_intelligence.ingestion.domain.event import Event
from incident_intelligence.investigation.application.fault_injection import (
    TOOL_ERROR,
    TOOL_TIMEOUT,
    FaultInjector,
)
from incident_intelligence.investigation.application.ports import Tool, ToolDataAbsentError
from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.decision import InjectedFault
from incident_intelligence.investigation.domain.finding import Finding, FindingKind, ToolCall
from incident_intelligence.investigation.domain.investigation import StepOutcome
from incident_intelligence.investigation.domain.json_schema import schema_errors

LOGS_SEARCH = "logs.search"
TRACE_SPAN_PATH = "trace.span_path"
METRICS_SIGNALS = "metrics.signals"
CHANGES_CANDIDATES = "changes.candidates"

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_ATTEMPTS = 2
MAX_LOG_GROUPS = 15
MAX_SIGNALS = 15
MAX_CHANGES = 5
MAX_FALLBACK_SPANS = 10
MESSAGE_PREFIX = 120
SUMMARY_MESSAGE = 160
# 호출 측 증상 신호: 하위 호출 대기 실패(timeout)를 호출 측에서 센 값 → 원인 서비스 직접 측정 아님
SYMPTOM_SIGNALS = frozenset({SignalKind.CLIENT_TIMEOUT})


def _window(context: InvestigationContext, seconds: float) -> tuple[Any, Any]:
    margin = timedelta(seconds=seconds)
    return context.started_at - margin, context.ended_at + margin


class _RunCache[T]:
    """실행 1개 단위 원본 캐시 (같은 실행 Incident 연속 조사). 동시 적재 방지 잠금."""

    def __init__(self, load: Callable[[str], T]) -> None:
        self._load = load
        self._lock = threading.Lock()
        self._run_id: str | None = None
        self._value: T | None = None

    def get(self, run_id: str) -> T:
        with self._lock:
            if self._run_id != run_id:
                self._value = self._load(run_id)
                self._run_id = run_id
            return self._value  # type: ignore[return-value]


class LogSearchTool:
    name = LOGS_SEARCH
    description = (
        "Error log events (WARN/ERROR) of the incident time window, grouped by service, error code and message. "
        "args: service (optional), trace_id (optional), window_seconds (optional, margin around incident, "
        "default 60)"
    )
    args_schema: Mapping[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "service": {"type": "string", "minLength": 1, "maxLength": 100},
            "trace_id": {"type": "string", "minLength": 1, "maxLength": 64},
            "window_seconds": {"type": "number", "minimum": 0, "maximum": 900},
        },
    }

    def __init__(self, events: EventRepository) -> None:
        self._events = _RunCache(events.list_events)

    def run(self, context: InvestigationContext, args: Mapping[str, Any]) -> list[Finding]:
        start, end = _window(context, float(args.get("window_seconds", 60)))
        service = args.get("service")
        trace_id = args.get("trace_id")
        groups: dict[tuple[str, str, str], list[Event]] = {}
        for event in self._events.get(context.run_id):
            if not start <= event.observed_at <= end:
                continue
            if service is not None and event.service != service:
                continue
            if trace_id is not None and event.trace_id != trace_id:
                continue
            key = (event.service, event.error_code or "-", event.message[:MESSAGE_PREFIX])
            groups.setdefault(key, []).append(event)
        ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))[:MAX_LOG_GROUPS]
        return [
            Finding(
                FindingKind.LOG,
                f"{context.run_id}/{events[0].source}",
                frozenset({svc}),
                True,
                f"{svc} {events[0].level or '-'} {code} x{len(events)}: {message[:SUMMARY_MESSAGE]}",
            )
            for (svc, code, message), events in ordered
        ]


class TraceSpanPathTool:
    name = TRACE_SPAN_PATH
    description = (
        "Span path of one trace from the edge span down to the deepest error (or dominant latency) span, plus "
        "the rule-based attribution of that span to a service. args: trace_id (required)"
    )
    args_schema: Mapping[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["trace_id"],
        "properties": {"trace_id": {"type": "string", "minLength": 1, "maxLength": 64}},
    }

    def __init__(self, traces: TraceSource) -> None:
        self._traces = _RunCache[TraceIndex | None](traces.read_traces)

    def run(self, context: InvestigationContext, args: Mapping[str, Any]) -> list[Finding]:
        trace_id = str(args["trace_id"])
        index = self._traces.get(context.run_id)
        if index is None:
            raise ToolDataAbsentError("trace_file_absent")
        spans = index.spans_of(trace_id)
        if not spans:
            raise ToolDataAbsentError("trace_not_found")
        finding = find_root_cause(spans)
        if finding is None:
            longest = sorted(spans, key=lambda span: (-span.duration_ns, span.span_id))[:MAX_FALLBACK_SPANS]
            steps = [span.step() for span in longest]
        else:
            steps = list(finding.path)
        findings = [
            Finding(
                FindingKind.SPAN,
                f"{trace_id}/{step.span_id}",
                frozenset({step.service}),
                step.error,
                f"{step.service} '{step.name}' {step.duration_ms:g} ms error={str(step.error).lower()}",
            )
            for step in steps
        ]
        if finding is not None:
            cause = finding.candidate
            findings.append(
                Finding(
                    FindingKind.TRACE,
                    trace_id,
                    frozenset({cause.service}),
                    True,
                    f"trace {trace_id}: deepest error/latency attributed to service {cause.service} "
                    f"(operation {cause.operation}, error type {cause.error_type})",
                )
            )
        return findings


class MetricSignalsTool:
    name = METRICS_SIGNALS
    description = (
        "Metric anomaly signals (pool saturation, client timeout, server error, latency shift) per service in "
        "snapshot intervals overlapping the incident window. args: service (optional), window_seconds "
        "(optional, margin around incident, default 120)"
    )
    args_schema: Mapping[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "service": {"type": "string", "minLength": 1, "maxLength": 100},
            "window_seconds": {"type": "number", "minimum": 0, "maximum": 1800},
        },
    }

    def __init__(self, metrics: MetricSnapshotSource) -> None:
        self._timelines = _RunCache(lambda run_id: MetricTimeline.of(metrics.read_snapshots(run_id)))

    def run(self, context: InvestigationContext, args: Mapping[str, Any]) -> list[Finding]:
        timeline = self._timelines.get(context.run_id)
        if not timeline.intervals:
            raise ToolDataAbsentError("metric_snapshots_absent")
        low, high = _window(context, float(args.get("window_seconds", 120)))
        service = args.get("service")
        selected: dict[str, MetricSignal] = {}
        for name, intervals in timeline.intervals.items():
            if service is not None and name != service:
                continue
            for start, end, signals in intervals:
                if end < low or start > high:
                    continue
                for signal in signals:
                    selected.setdefault(f"{signal.location}#{signal.kind.value}#{signal.series}", signal)
        ordered = sorted(
            selected.items(),
            key=lambda item: (SIGNAL_RANK[item[1].kind], -item[1].value, item[1].service, item[0]),
        )[:MAX_SIGNALS]
        return [
            Finding(
                FindingKind.METRIC,
                ref,
                frozenset({signal.service}),
                True,
                f"{signal.kind.value} {signal.service} {signal.series} value={signal.value:g} "
                f"interval {signal.start:%H:%M:%S}-{signal.end:%H:%M:%S}",
                symptom=signal.kind in SYMPTOM_SIGNALS,
            )
            for ref, signal in ordered
        ]


class ChangeCandidatesTool:
    name = CHANGES_CANDIDATES
    description = (
        "Configuration changes shortly before the incident start, ranked by evidence match (b1). "
        "args: service (optional, change target service)"
    )
    args_schema: Mapping[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"service": {"type": "string", "minLength": 1, "maxLength": 100}},
    }

    def __init__(self, changes: ChangeRepository, window_seconds: float) -> None:
        self._changes = changes
        self._window = timedelta(seconds=window_seconds)

    def run(self, context: InvestigationContext, args: Mapping[str, Any]) -> list[Finding]:
        if context.ranking is None:
            raise ToolDataAbsentError("incident_ranking_context_absent")
        candidates = self._changes.list_between(*candidate_window(context.ranking, self._window))
        service = args.get("service")
        ranked = [
            item
            for item in rank_changes(context.ranking, candidates, ChangeRankingMethod.B1, self._window)
            if service is None or item.change.target_service == service
        ][:MAX_CHANGES]
        return [
            Finding(
                FindingKind.CHANGE,
                f"change/{item.change.change_id}",
                frozenset({item.change.target_service}),
                True,
                f"rank {item.rank}: {item.change.key} {item.change.previous_value}->{item.change.new_value} "
                f"{item.lead_seconds:g}s before incident start (match {item.match.value})",
            )
            for item in ranked
        ]


@dataclass(frozen=True)
class ToolExecution:
    call: ToolCall
    outcome: StepOutcome
    findings: tuple[Finding, ...]
    error: str | None
    attempts: int
    duration_ms: float
    injected: tuple[InjectedFault, ...] = ()

    def output(self) -> dict[str, Any]:
        return {"attempts": self.attempts, "findings": [finding.to_dict() for finding in self.findings]}


logger = logging.getLogger(__name__)


class ToolHook(Protocol):
    """도구 호출 전후 훅.

    Attribution: concept adapted from Agno tool hooks (Apache-2.0). No source
    code copied; before/after synchronous shape is this repository's own.

    before는 호출 직전 1회, after는 실행 결과 확정 직후 1회(REJECTED·TIMEOUT 포함).
    두 단계 모두 등록 순서대로 호출.

    훅 예외 정책: 예외는 WARNING 로그로 남기고 삼킨다. 훅 오류가 도구 실행·결과 기록을 깨지 않는다.
    BaseException(KeyboardInterrupt, SystemExit)은 격리 대상이 아니며 그대로 전파한다.
    두 메서드 모두 no-op 기본 구현이므로 하위 클래스는 필요한 단계만 재정의한다 (Protocol 구조적 구현 시
    두 메서드를 모두 제공해야 함).
    """

    def before(self, context: InvestigationContext, call: ToolCall) -> None:
        """호출 직전. 기본 no-op."""

    def after(self, context: InvestigationContext, call: ToolCall, execution: ToolExecution) -> None:
        """결과 확정 직후. 기본 no-op."""


def _notify_hooks(hooks: Sequence[ToolHook], phase: str, *args: Any) -> None:
    for hook in hooks:
        try:
            getattr(hook, phase)(*args)
        except Exception:  # noqa: BLE001 — 훅 오류는 도구 실행을 깨지 않는다
            logger.warning("tool hook %s failed in %s", type(hook).__name__, phase, exc_info=True)


class ToolTimeoutError(Exception):
    pass


def _run_with_timeout(tool: Tool, context: InvestigationContext, args: Mapping[str, Any], timeout: float):
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = tool.run(context, args)
        except BaseException as error:  # noqa: BLE001 — 호출 스레드로 전달
            box["error"] = error

    thread = threading.Thread(target=target, name=f"tool-{tool.name}", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise ToolTimeoutError(f"exceeded {timeout:g}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


class ToolExecutor:
    def __init__(
        self,
        tools: Sequence[Tool],
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        hooks: Sequence[ToolHook] = (),
        perf_counter: Callable[[], float] = time.perf_counter,
    ) -> None:
        if max_attempts < 1 or timeout_seconds <= 0:
            raise ValueError("max_attempts ≥ 1, timeout_seconds > 0")
        self._tools = {tool.name: tool for tool in tools}
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._hooks = tuple(hooks)
        self._perf_counter = perf_counter

    @property
    def allowed(self) -> frozenset[str]:
        return frozenset(self._tools)

    def describe(self) -> list[dict[str, str]]:
        return [{"tool": name, "description": tool.description} for name, tool in sorted(self._tools.items())]

    def execute(self, context: InvestigationContext, call: ToolCall, faults: FaultInjector) -> ToolExecution:
        _notify_hooks(self._hooks, "before", context, call)
        execution = self._execute(context, call, faults)
        _notify_hooks(self._hooks, "after", context, call, execution)
        return execution

    def _execute(self, context: InvestigationContext, call: ToolCall, faults: FaultInjector) -> ToolExecution:
        started = self._perf_counter()
        tool = self._tools.get(call.tool)
        if tool is None:
            return ToolExecution(call, StepOutcome.REJECTED, (), f"tool not allowed: {call.tool}", 0, 0.0)
        errors = schema_errors(dict(call.args), tool.args_schema, "$.args")
        if errors:
            return ToolExecution(call, StepOutcome.REJECTED, (), "; ".join(errors), 0, 0.0)
        before = len(faults.injected)
        outcome, error, findings, attempts = StepOutcome.ERROR, "not executed", (), 0
        for attempt in range(1, self._max_attempts + 1):
            attempts = attempt
            injected = faults.tool_fault(call.tool)
            if injected == TOOL_TIMEOUT:
                outcome, error = StepOutcome.TIMEOUT, f"injected timeout (attempt {attempt})"
                continue
            if injected == TOOL_ERROR:
                outcome, error = StepOutcome.ERROR, f"injected error (attempt {attempt})"
                continue
            try:
                result = _run_with_timeout(tool, context, call.args, self._timeout)
            except ToolDataAbsentError as absent:
                outcome, error, findings = StepOutcome.NOT_FOUND, str(absent), ()
                break
            except ToolTimeoutError as timeout:
                outcome, error = StepOutcome.TIMEOUT, f"{timeout} (attempt {attempt})"
                continue
            except Exception as failure:  # noqa: BLE001 — 도구 오류는 단계 기록으로 남기고 재시도
                outcome, error = StepOutcome.ERROR, f"{type(failure).__name__}: {failure} (attempt {attempt})"
                continue
            kept = tuple(_drop_traces(result, faults))
            if result and not kept:
                outcome, error, findings = StepOutcome.NOT_FOUND, "trace_not_found", ()
            else:
                outcome, error, findings = StepOutcome.OK, None, kept
            break
        faults.settle_tool(call.tool, outcome.is_lookup_failure)
        duration_ms = (self._perf_counter() - started) * 1000
        return ToolExecution(call, outcome, findings, error, attempts, duration_ms, faults.injected[before:])


def _drop_traces(findings: Sequence[Finding], faults: FaultInjector) -> list[Finding]:
    """trace 근거 누락 주입: 누락 대상 trace의 TRACE·SPAN 근거 제거."""
    kept = []
    for finding in findings:
        if finding.kind in (FindingKind.TRACE, FindingKind.SPAN):
            trace_id = finding.ref.split("/", 1)[0]
            if faults.drops_trace(trace_id):
                continue
        kept.append(finding)
    return kept
