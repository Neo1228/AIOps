"""Incident별 후보 변경 순위와 내보내기 (P3-03·P3-04, 공유 계약 change-ranking-export.v1).

Incident = a7 판정의 Incident(소속 판정 NEW·REPEAT·ATTACHED). 입력:
- 시작 시각: 소속 Event 중 가장 이른 관측 시각
- 원인 후보: Incident 생성 판정(NEW·REPEAT)의 판정 근거 후보(a7 규칙 판 기록 그대로), 없으면 소속 판정 중 첫 후보
- trace 경로 서비스: 소속 Event 근거(`event_evidence.span_path`)의 서비스 합집합
- 서비스별 지표 근거 단어: 소속 Event 근거 지표 신호(`event_evidence.metric_signals`)의 신호 종류·지표 이름 단어
"""

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Any
from uuid import UUID

from incident_intelligence.change_tracking.application.ports import ChangeRepository
from incident_intelligence.change_tracking.domain.ranking import (
    ChangeRankingMethod,
    IncidentContext,
    RankedChange,
    candidate_window,
    rank_changes,
    signal_terms,
)
from incident_intelligence.correlation.application.ports import JudgedEvent, JudgmentRepository
from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.evidence.application.ports import EvidenceRepository
from incident_intelligence.evidence.domain.evidence import EventEvidence

DEFAULT_WINDOW_SECONDS = 300.0
# 순위 입력 Incident의 지문 방식: 원인 후보 근거를 쓰는 a7 (Phase 2 a7-v2 재사용, ROADMAP Phase 3)
INCIDENT_METHOD = FingerprintMethod.A7
EXPORT_FIELDS = (
    "run_id",
    "incident_id",
    "method",
    "incident_started_at",
    "window_seconds",
    "root_cause_candidate",
    "trace_path_services",
    "candidates",
    "processing_ms",
)


@dataclass(frozen=True)
class IncidentChangeRanking:
    context: IncidentContext
    method: ChangeRankingMethod
    window_seconds: float
    candidates: tuple[RankedChange, ...]
    processing_ms: float


def incident_contexts(
    judged: list[JudgedEvent], evidence_of: Callable[[str], dict[UUID, EventEvidence]]
) -> list[IncidentContext]:
    """a7 판정 → Incident별 순위 입력 (Incident 시작 시각 순)."""
    members: dict[UUID, list[JudgedEvent]] = defaultdict(list)
    for event in judged:
        if event.incident_id is not None:
            members[event.incident_id].append(event)
    contexts = []
    for incident_id, events in members.items():
        creating = [e for e in events if e.decision.is_reviewable]
        candidates = [e.evidence.candidate for e in creating + events if e.evidence and e.evidence.candidate]
        run_evidence = evidence_of(events[0].run_id)
        found = [e for event in events if (e := run_evidence.get(event.event_id)) is not None]
        services = {step.service for evidence in found for step in evidence.span_path}
        signals = signal_terms(signal for evidence in found for signal in evidence.metric_signals)
        contexts.append(
            IncidentContext(
                incident_id=incident_id,
                run_id=events[0].run_id,
                started_at=min(event.observed_at for event in events),
                root_cause=candidates[0] if candidates else None,
                path_services=frozenset(services),
                signal_terms=signals,
            )
        )
    return sorted(contexts, key=lambda context: (context.started_at, str(context.incident_id)))


class RankChanges:
    def __init__(
        self,
        judgments: JudgmentRepository,
        evidence: EvidenceRepository,
        changes: ChangeRepository,
        perf_counter: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._judgments = judgments
        self._evidence = evidence
        self._changes = changes
        self._perf_counter = perf_counter

    def execute(
        self, method: ChangeRankingMethod, window_seconds: float = DEFAULT_WINDOW_SECONDS
    ) -> list[IncidentChangeRanking]:
        if window_seconds <= 0:
            raise ValueError("window_seconds는 0보다 커야 함")
        cache: dict[str, dict[UUID, EventEvidence]] = {}

        def evidence_of(run_id: str) -> dict[UUID, EventEvidence]:
            if run_id not in cache:
                cache[run_id] = self._evidence.list_run(run_id)
            return cache[run_id]

        window = timedelta(seconds=window_seconds)
        contexts = incident_contexts(self._judgments.list_judged_events(INCIDENT_METHOD), evidence_of)
        rankings = []
        for context in contexts:
            started = self._perf_counter()
            candidates = self._changes.list_between(*candidate_window(context, window))
            ranked = rank_changes(context, candidates, method, window)
            elapsed_ms = (self._perf_counter() - started) * 1000
            rankings.append(IncidentChangeRanking(context, method, window_seconds, tuple(ranked), elapsed_ms))
        return rankings


def export_record(ranking: IncidentChangeRanking) -> dict[str, Any]:
    context = ranking.context
    cause = context.root_cause
    record = {
        "run_id": context.run_id,
        "incident_id": str(context.incident_id),
        "method": ranking.method.value,
        "incident_started_at": context.started_at.astimezone(UTC).isoformat(),
        "window_seconds": ranking.window_seconds,
        "root_cause_candidate": (
            {"service": cause.service, "operation": cause.operation, "error_type": cause.error_type}
            if cause
            else None
        ),
        "trace_path_services": sorted(context.path_services),
        "candidates": [
            {
                "rank": ranked.rank,
                "kind": ranked.change.kind.value,
                "target_service": ranked.change.target_service,
                "key": ranked.change.key,
                "version": ranked.change.version,
                "previous_value": ranked.change.previous_value,
                "new_value": ranked.change.new_value,
                "changed_at": ranked.change.changed_at.astimezone(UTC).isoformat(),
                "lead_seconds": ranked.lead_seconds,
                "match": ranked.match.value,
                "matched_terms": list(ranked.matched_terms),
            }
            for ranked in ranking.candidates
        ],
        "processing_ms": round(ranking.processing_ms, 3),
    }
    return {name: record[name] for name in EXPORT_FIELDS}
