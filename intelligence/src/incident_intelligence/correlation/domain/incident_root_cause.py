"""a7 Incident 단위 원인 후보 (P2-06): 실행 안 Event 근거를 모아 2차 증상 배제. 규칙 기반, LLM 미사용 (AGENTS.md R5).

Event 1건의 원인 후보만 쓰면 같은 장애의 2차 증상(연쇄 지연·잔류 오류)을 원인으로 선택 (EXP-0008).
Incident 경계 = 실행(run 경계 = 장애 종료 근사)이므로 실행 안 전체 후보를 비교해 주 원인 서비스 1개 결정.

| 단계 | 규칙 |
| --- | --- |
| 근거 등급 | 0 = trace 오류 후보, 1 = 지표 오류 신호 후보, 2 = 지연(`latency`) 후보 (오류 span·신호 없음). 작을수록 강함 |
| 후보 지지 | 고유 trace 수 (지표 근거는 Event 수). 시작 시각(onset) = 해당 Event의 가장 이른 시각 |
| 서비스 지지 | 서비스별 최강 등급 후보의 고유 trace 합집합 수, 그 후보들의 최초 시각 |
| 주 원인 서비스 | (등급, 지지 내림차순, 시작 시각, 이름) 최소 |
| 주 원인 후보 | 주 원인 서비스 최강 등급 후보 중 (지지 내림차순, 시작 시각, 키) 최소 |

Event 후보 처리 (`CandidateSelection`, 위에서 아래로 첫 일치):

| 조건 | 처리 |
| --- | --- |
| 주 원인 서비스의 후보 | 자기 후보 유지 (같은 서비스의 오류 유형 차이, 예: `http_500`·`timeout`) |
| 다른 서비스가 주 원인과 같은 등급, 지지 ≥ 주 원인 지지 × `CONFLICT_SUPPORT_RATIO` | 근거 충돌 → 판단 보류 (후보 없음) |
| 다른 서비스 후보, 후보 시작 시각 ≥ 주 원인 시작 | 2차 증상 → 주 원인 후보로 대체 |
| 다른 서비스 후보, 더 이른 시작 (약한 등급·적은 지지) | 독립 사건(직전 실행 잔류·단발 오류) → 자기 후보 유지 |
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from incident_intelligence.evidence.domain.evidence import EventEvidence, EvidenceKind, RootCauseCandidate

# 판정 근거(judgment.evidence)에 기록하는 a7 원인 후보 규칙 판. 기록 없음 = v1 (Event 1건 후보, EXP-0008)
ROOT_CAUSE_RULE = "a7-v2"
# 근거 충돌 기준: 주 원인과 같은 등급인 다른 서비스 지지의 주 원인 대비 비율 (가정값, 학습 분리 최대 0.21로 미도달)
CONFLICT_SUPPORT_RATIO = 0.5
LATENCY_ERROR_TYPE = "latency"


class CandidateSelection(StrEnum):
    PRIMARY = "PRIMARY"  # 주 원인 서비스의 후보 (자기 후보 유지)
    CONFLICT = "CONFLICT"  # 주 원인과 같은 등급·비슷한 지지의 다른 서비스 → 판단 보류
    SECONDARY_SYMPTOM = "SECONDARY_SYMPTOM"  # 주 원인 뒤 시작한 다른 서비스 후보 → 주 원인 후보
    INDEPENDENT = "INDEPENDENT"  # 주 원인 전 시작, 약한 근거·적은 지지 → 자기 후보 유지


def evidence_tier(evidence: EventEvidence) -> int | None:
    """근거 등급: 0 trace 오류, 1 지표 오류 신호, 2 지연. 후보 없으면 None."""
    candidate = evidence.candidate
    if candidate is None:
        return None
    if candidate.error_type == LATENCY_ERROR_TYPE:
        return 2
    return 0 if evidence.kind is EvidenceKind.TRACE else 1


@dataclass(frozen=True)
class CandidateSupport:
    candidate: RootCauseCandidate
    tier: int
    support: int
    onset: datetime


@dataclass(frozen=True)
class ServiceSupport:
    service: str
    tier: int
    support: int
    onset: datetime


@dataclass(frozen=True)
class IncidentRootCause:
    """실행 1개의 주 원인 후보와 후보·서비스별 지지. primary None = 실행 안 후보 없음."""

    primary: RootCauseCandidate | None
    candidates: Mapping[str, CandidateSupport]
    services: Mapping[str, ServiceSupport]

    def resolve(
        self, evidence: EventEvidence | None
    ) -> tuple[RootCauseCandidate | None, CandidateSelection | None]:
        """Event 근거 → (판정에 쓸 원인 후보, 처리 구분). 후보 없는 근거는 (None, None)."""
        own = evidence.candidate if evidence is not None else None
        if own is None or self.primary is None:
            return own, None
        primary = self.services[self.primary.service]
        if own.service == primary.service:
            return own, CandidateSelection.PRIMARY
        other = self.services[own.service]
        if other.tier == primary.tier and other.support >= CONFLICT_SUPPORT_RATIO * primary.support:
            return None, CandidateSelection.CONFLICT
        if self.candidates[own.key].onset >= primary.onset:
            return self.primary, CandidateSelection.SECONDARY_SYMPTOM
        return own, CandidateSelection.INDEPENDENT


def incident_root_cause(observations: Iterable[tuple[datetime, EventEvidence]]) -> IncidentRootCause:
    """observations = (Event 시각, Event 근거). 판정 제외 Event(정책 거절)는 호출 측에서 제외."""
    units: dict[str, set[str]] = defaultdict(set)
    onsets: dict[str, datetime] = {}
    tiers: dict[str, int] = {}
    found: dict[str, RootCauseCandidate] = {}
    for observed_at, evidence in observations:
        tier = evidence_tier(evidence)
        candidate = evidence.candidate
        if tier is None or candidate is None:
            continue
        key = candidate.key
        found[key] = candidate
        tiers[key] = min(tier, tiers.get(key, tier))
        traced = evidence.kind is EvidenceKind.TRACE and evidence.trace_id
        units[key].add(f"trace:{evidence.trace_id}" if traced else f"event:{evidence.event_id}")
        onsets[key] = min(observed_at, onsets.get(key, observed_at))
    candidates = {
        key: CandidateSupport(found[key], tiers[key], len(units[key]), onsets[key]) for key in found
    }
    if not candidates:
        return IncidentRootCause(None, {}, {})
    by_service: dict[str, list[CandidateSupport]] = defaultdict(list)
    for support in candidates.values():
        by_service[support.candidate.service].append(support)
    services: dict[str, ServiceSupport] = {}
    strongest: dict[str, list[CandidateSupport]] = {}
    for service, members in by_service.items():
        tier = min(member.tier for member in members)
        strongest[service] = [member for member in members if member.tier == tier]
        covered = set().union(*(units[member.candidate.key] for member in strongest[service]))
        onset = min(member.onset for member in strongest[service])
        services[service] = ServiceSupport(service, tier, len(covered), onset)
    chosen = min(services.values(), key=lambda s: (s.tier, -s.support, s.onset, s.service))
    primary = min(
        strongest[chosen.service], key=lambda member: (-member.support, member.onset, member.candidate.key)
    )
    return IncidentRootCause(primary.candidate, candidates, services)
