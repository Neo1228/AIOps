"""Investigation 입력 Context (P4-01 Context Builder 산출물): 기존 분석 결과만 사용.

- Incident: a7 판정 Incident(소속 Event 시간 범위·서비스별 Event 수)
- 원인 후보: a7-v2 Incident 단위 후보(판정 근거 `candidate`)와 처리 구분(`selection`)
- 근거 참조: 소속 Event 근거의 trace_id·span 경로 서비스, 지표 신호
- 후보 변경: b1 순위 상위 (변경 기록 있을 때만)

Context 값은 LLM 입력과 규칙 기반 첫 조사 계획에 쓰고, 근거로 인용 불가(인용 근거 = 도구 결과만).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID

from incident_intelligence.change_tracking.domain.ranking import IncidentContext, RankedChange
from incident_intelligence.evidence.domain.evidence import MetricSignalRef, RootCauseCandidate


@dataclass(frozen=True)
class InvestigationContext:
    incident_id: UUID
    run_id: str
    started_at: datetime
    ended_at: datetime
    fingerprint: str
    event_counts: Mapping[str, int]  # 서비스 → 소속 오류 Event 수
    root_cause_candidate: RootCauseCandidate | None
    selection: str | None
    trace_ids: tuple[str, ...]
    path_services: tuple[str, ...]
    metric_signals: tuple[MetricSignalRef, ...]
    change_candidates: tuple[RankedChange, ...]
    ranking: IncidentContext | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_counts", MappingProxyType(dict(self.event_counts)))
        if self.ended_at < self.started_at:
            raise ValueError("ended_at은 started_at 이후")

    def to_prompt(self) -> dict[str, Any]:
        """LLM 입력용 요약 (근거 ID 없음)."""
        cause = self.root_cause_candidate
        return {
            "incident_id": str(self.incident_id),
            "started_at": self.started_at.astimezone(UTC).isoformat(),
            "ended_at": self.ended_at.astimezone(UTC).isoformat(),
            "error_events_by_service": dict(sorted(self.event_counts.items())),
            "rule_based_candidate": (
                {"service": cause.service, "operation": cause.operation, "error_type": cause.error_type}
                if cause
                else None
            ),
            "candidate_selection": self.selection,
            "trace_ids": list(self.trace_ids),
            "trace_path_services": list(self.path_services),
            "metric_signals": [
                {"kind": signal.kind, "service": signal.service, "series": signal.series}
                for signal in self.metric_signals
            ],
            "recent_changes": [
                {
                    "target_service": ranked.change.target_service,
                    "key": ranked.change.key,
                    "lead_seconds": ranked.lead_seconds,
                }
                for ranked in self.change_candidates
            ],
        }
