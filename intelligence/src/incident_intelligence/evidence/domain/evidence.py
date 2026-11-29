"""오류 Event 1건의 원인 후보와 근거 (P2-01·P2-02). 규칙 기반, LLM 미사용 (AGENTS.md R5).

| 종류(kind) | 원인 후보 출처 | 근거 |
| --- | --- | --- |
| TRACE | Event의 trace에서 고른 span (`trace.find_root_cause`) | trace_id, 엣지 → 후보 span 경로 |
| METRIC | trace 부재 시 Event 시각 구간의 지표 이상 신호 (`metric.candidate_of`) | 신호 목록(스냅샷 파일·시계열·변화량) |
| NONE | 후보 없음 (판단 보류 근거) | trace 부재 사유, 지표 신호 없음 |
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class EvidenceKind(StrEnum):
    TRACE = "TRACE"
    METRIC = "METRIC"
    NONE = "NONE"


class TraceLink(StrEnum):
    """Event와 trace 연결 방식."""

    EVENT_TRACE_ID = "EVENT_TRACE_ID"  # 서비스 로그의 trace_id 필드
    EDGE_SPAN_TIME_MATCH = (
        "EDGE_SPAN_TIME_MATCH"  # 부하 결과: 시작 시각·상태 코드가 맞는 trace 루트 SERVER span
    )
    # 상시 감시 이상 구간의 이상 trace 다수 후보 (P7-02, `monitoring.domain.window_evidence`)
    ANOMALY_WINDOW = "ANOMALY_WINDOW"


@dataclass(frozen=True)
class RootCauseCandidate:
    """원인 후보: 서비스·정규화 연산·오류 유형 (`timeout`, `http_<code>`, 예외 클래스 단순 이름, `latency`)."""

    service: str
    operation: str
    error_type: str

    def __post_init__(self) -> None:
        if not self.service or not self.operation or not self.error_type:
            raise ValueError("service·operation·error_type 필수")

    @property
    def key(self) -> str:
        return f"{self.service} {self.operation} {self.error_type}"


@dataclass(frozen=True)
class SpanStep:
    """근거 span 1개 (엣지 → 원인 후보 경로의 한 단계)."""

    span_id: str
    service: str
    name: str
    duration_ms: float
    error: bool


@dataclass(frozen=True)
class MetricSignalRef:
    """지표 근거 1건: 스냅샷 파일 위치, 신호 종류, 시계열, 변화량(또는 게이지 값)."""

    kind: str
    service: str
    location: str
    series: str
    value: float


@dataclass(frozen=True)
class EventEvidence:
    event_id: UUID
    run_id: str
    kind: EvidenceKind
    candidate: RootCauseCandidate | None
    collected_at: datetime
    processing_ms: float
    trace_id: str | None = None
    trace_link: TraceLink | None = None
    span_path: tuple[SpanStep, ...] = ()
    metric_signals: tuple[MetricSignalRef, ...] = field(default_factory=tuple)
    absence_reason: str | None = None  # trace(또는 지표) 근거 부재 사유

    def __post_init__(self) -> None:
        if (self.kind is EvidenceKind.NONE) != (self.candidate is None):
            raise ValueError("NONE만 원인 후보 없음")
        if self.kind is EvidenceKind.TRACE and (self.trace_id is None or not self.span_path):
            raise ValueError("TRACE 근거는 trace_id와 span 경로 필수")
        if self.kind is EvidenceKind.METRIC and not self.metric_signals:
            raise ValueError("METRIC 근거는 지표 신호 필수")
        if self.kind is EvidenceKind.NONE and not self.absence_reason:
            raise ValueError("NONE 근거는 부재 사유 필수")
        if self.processing_ms < 0:
            raise ValueError("processing_ms는 0 이상")

    @property
    def span_ids(self) -> tuple[str, ...]:
        return tuple(step.span_id for step in self.span_path)
