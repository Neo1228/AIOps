"""이상 1건의 실시간 원인 후보 근거 (P7-02). 실행 산출물(run_id) 없이 Collector trace 파일의 이상 구간 trace 사용.

| 순서 | 규칙 |
| --- | --- |
| 대상 trace | 진입 시각이 `[onset − lookback, 판정 시각]` 안, 이상 서비스 관련 span(그 서비스 span 또는 그 서비스 호출 span, `peer_service_of`) 포함 |
| 이상 trace | ERRORS·SATURATION: 관련 오류 span 존재 / TIMEOUT: 관련 timeout 오류 span 존재 / LATENCY: 관련 span 지속 시간 ≥ 감지 임계(p95 이상 하한) (P8-01). 임계 미기록 감지만 대상 중 진입 지연 상위 `SLOW_SHARE`(최소 1개) |
| trace 근거 | 이상 trace마다 `trace.find_root_cause` → 지지 trace 수 최다 후보 (동률: 가장 이른 trace, 키 순). 대표 trace = 그 후보의 가장 이른 trace |
| 지표 근거 | 이상 trace 없음 + 자원 라벨 있는 포화 신호: (서비스, `db.client.connection pool=<자원>`, `saturation`·`timeout`) (`metric.py` 후보 이름 규칙) |
| 근거 없음 | 그 밖: NONE (`no_window_trace`) → a7 판단 보류 |

관련 오류 한정 이유: 다른 의존성의 상시 오류(예: 외부 제공자 장애)가 같은 구간 trace에 섞여도 이상 서비스와 무관한 후보 배제.
지연 한정 이유 (EXP-0013): 진입 지연 상위 trace = 이상 서비스와 무관하게 늘 느린 호출(LLM 호출 등) 선택 → 원인 오귀속. 이상 서비스 관련 span 자체의 지연으로 한정.
"""

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from incident_intelligence.evidence.domain.evidence import MetricSignalRef, RootCauseCandidate
from incident_intelligence.evidence.domain.trace import (
    Span,
    TraceFinding,
    error_type_of,
    find_root_cause,
    peer_service_of,
)
from incident_intelligence.monitoring.domain.detection import Signal, SignalFamily

SLOW_SHARE = 0.1
NO_WINDOW_TRACE = "no_window_trace"


@dataclass(frozen=True)
class WindowFinding:
    trace_id: str
    finding: TraceFinding
    support: int  # 같은 후보를 지지하는 이상 trace 수
    abnormal_traces: int


def _entry_start(spans: Sequence[Span]) -> int:
    return min(span.start_ns for span in spans)


def _entry_duration(spans: Sequence[Span]) -> int:
    return max(span.end_ns for span in spans) - _entry_start(spans)


def _touches(span: Span, service: str) -> bool:
    return span.service == service or peer_service_of(span) == service


def abnormal_traces(
    family: SignalFamily,
    service: str,
    traces: Sequence[Sequence[Span]],
    latency_threshold: float | None = None,
) -> list[Sequence[Span]]:
    """latency_threshold = 감지 이상 하한(초). LATENCY 계열만 사용."""
    related = [spans for spans in traces if spans and any(_touches(span, service) for span in spans)]
    match family:
        case SignalFamily.LATENCY if latency_threshold is not None:
            limit_ns = latency_threshold * 1e9
            return [
                spans
                for spans in related
                if any(_touches(span, service) and span.duration_ns >= limit_ns for span in spans)
            ]
        case SignalFamily.LATENCY:
            if not related:
                return []
            count = max(1, math.ceil(len(related) * SLOW_SHARE))
            return sorted(related, key=lambda spans: (-_entry_duration(spans), _entry_start(spans)))[:count]
        case SignalFamily.TIMEOUT:
            return [
                spans
                for spans in related
                if any(
                    span.is_error and _touches(span, service) and error_type_of(span) == "timeout"
                    for span in spans
                )
            ]
        case SignalFamily.ERRORS | SignalFamily.SATURATION:
            return [
                spans for spans in related if any(span.is_error and _touches(span, service) for span in spans)
            ]


def window_finding(
    family: SignalFamily,
    service: str,
    traces: Sequence[Sequence[Span]],
    latency_threshold: float | None = None,
) -> WindowFinding | None:
    abnormal = abnormal_traces(family, service, traces, latency_threshold)
    findings: list[tuple[int, str, TraceFinding]] = []
    for spans in abnormal:
        finding = find_root_cause(spans)
        if finding is not None:
            findings.append((_entry_start(spans), spans[0].trace_id, finding))
    if not findings:
        return None
    support = Counter(finding.candidate.key for _, _, finding in findings)
    first_seen: dict[str, tuple[int, str, TraceFinding]] = {}
    for start, trace_id, finding in sorted(findings, key=lambda item: (item[0], item[1])):
        first_seen.setdefault(finding.candidate.key, (start, trace_id, finding))
    key = min(support, key=lambda candidate: (-support[candidate], first_seen[candidate][0], candidate))
    _, trace_id, finding = first_seen[key]
    return WindowFinding(trace_id, finding, support[key], len(abnormal))


def metric_candidate(signal: Signal, service: str, resource: str | None) -> RootCauseCandidate | None:
    if signal.family is not SignalFamily.SATURATION or not resource:
        return None
    error_type = "timeout" if signal is Signal.POOL_TIMEOUT else "saturation"
    return RootCauseCandidate(service, f"db.client.connection pool={resource}", error_type)


def signal_ref(signal: Signal, service: str, location: str, series: str, value: float) -> MetricSignalRef:
    return MetricSignalRef(signal.value, service, location, series, round(value, 6))
