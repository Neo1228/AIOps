"""Incident별 후보 변경 순위 (P3-03 b0, P3-04 b1). 규칙 기반, LLM 미사용 (AGENTS.md R5).

후보 = 변경 시각 ∈ [Incident 시작 − window, Incident 시작]. 앞섬(lead) = Incident 시작 − 변경 시각.

| 방식 | 정렬 키 (작을수록 상위) | 근거 |
| --- | --- | --- |
| b0 | (앞섬, key, version) | 시간 근접성 단독 (PROJECT.md §7.3 첫 요소, 기준선) |
| b1 | (근거 일치 등급, −지표 관련 단어 수, 앞섬, key, version) | 서비스 일치 → 같은 서비스 안 지표 근거 관련성 → 시간 근접 |

근거 일치 등급: a7 원인 후보 서비스 = 변경 대상 > 변경 대상이 trace 경로 서비스 > 불일치.

지표 관련 단어(같은 등급 안 구분, 같은 서비스에 변경이 여럿일 때):
- 변경 단어 = 변경 항목 마지막 경로 조각(`db-max-pool-size`)의 단어, 근거 단어 = Incident 소속 Event 근거 중 변경 대상
  서비스의 지표 신호 종류(`POOL_SATURATION`)와 지표 이름(`hikaricp_connections_pending`, 라벨 제외)의 단어
- 단어 = 소문자 영숫자 조각, 길이 4 이상 복수형 끝 `s` 제거, 길이 2 이하·숫자 제외
- 관련 단어 수 = 교집합 크기. 이름 목록·시나리오 정보 없는 일반 규칙
- 근거 범위 선택(train 한정 설계): 연산 이름(`POST /v1/quota-reservations`)·지표 라벨(`http_route`)은 요청 식별자라
  제외 → API 이름을 닮은 설정(예: 예약 관련 키)의 우연 일치 방지. 신호 종류·지표 이름은 자원·동작 측정 대상을 나타냄
- 연산(operation) ↔ 설정 항목 대응표는 미사용 (학습 시나리오 맞춤 규칙 방지, ROADMAP P3-04)

변경 → 증상 선후: 후보 구간 상한 = Incident 시작 (시작 뒤 변경은 원인 후보 제외).
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID

from incident_intelligence.change_tracking.domain.change import ChangeEvent
from incident_intelligence.evidence.domain.evidence import MetricSignalRef, RootCauseCandidate

WORD = re.compile(r"[a-z0-9]+")
MIN_TERM_LENGTH = 3
PLURAL_MIN_LENGTH = 4


class ChangeRankingMethod(StrEnum):
    B0 = "b0"  # 시간 근접
    B1 = "b1"  # 근거 일치 등급 + 지표 관련 단어 + 시간 근접


class EvidenceMatch(StrEnum):
    ROOT_CAUSE_SERVICE = "ROOT_CAUSE_SERVICE"
    TRACE_PATH_SERVICE = "TRACE_PATH_SERVICE"
    NONE = "NONE"

    @property
    def tier(self) -> int:
        return list(EvidenceMatch).index(self)


def terms(text: str) -> frozenset[str]:
    """단어 집합: 소문자 영숫자 조각, 숫자·짧은 조각 제외, 복수형 끝 `s` 제거."""
    found = set()
    for word in WORD.findall(text.lower()):
        if word.isdigit() or len(word) < MIN_TERM_LENGTH:
            continue
        if len(word) >= PLURAL_MIN_LENGTH and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        found.add(word)
    return frozenset(found)


def change_terms(change: ChangeEvent) -> frozenset[str]:
    """변경 항목 마지막 경로 조각의 단어 (서비스 경로 조각 제외)."""
    return terms(change.key.rsplit("/", 1)[-1])


def signal_terms(signals: Iterable[MetricSignalRef]) -> dict[str, frozenset[str]]:
    """서비스별 지표 근거 단어: 신호 종류 + 지표 이름(라벨 제외)."""
    by_service: dict[str, set[str]] = {}
    for signal in signals:
        name = signal.series.split("{", 1)[0]
        by_service.setdefault(signal.service, set()).update(terms(signal.kind) | terms(name))
    return {service: frozenset(words) for service, words in by_service.items()}


@dataclass(frozen=True)
class IncidentContext:
    """순위 산정 입력: Incident 시작 시각과 근거(원인 후보, trace 경로 서비스, 서비스별 지표 근거 단어)."""

    incident_id: UUID
    run_id: str
    started_at: datetime
    root_cause: RootCauseCandidate | None
    path_services: frozenset[str]
    signal_terms: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "signal_terms", MappingProxyType(dict(self.signal_terms)))


@dataclass(frozen=True)
class RankedChange:
    rank: int
    change: ChangeEvent
    lead_seconds: float
    match: EvidenceMatch
    matched_terms: tuple[str, ...] = ()


def evidence_match(context: IncidentContext, change: ChangeEvent) -> EvidenceMatch:
    if context.root_cause is not None and change.target_service == context.root_cause.service:
        return EvidenceMatch.ROOT_CAUSE_SERVICE
    if change.target_service in context.path_services:
        return EvidenceMatch.TRACE_PATH_SERVICE
    return EvidenceMatch.NONE


def matched_terms(context: IncidentContext, change: ChangeEvent) -> tuple[str, ...]:
    evidence = context.signal_terms.get(change.target_service, frozenset())
    return tuple(sorted(change_terms(change) & evidence))


def candidate_window(context: IncidentContext, window: timedelta) -> tuple[datetime, datetime]:
    return context.started_at - window, context.started_at


def rank_changes(
    context: IncidentContext, changes: Iterable[ChangeEvent], method: ChangeRankingMethod, window: timedelta
) -> list[RankedChange]:
    start, end = candidate_window(context, window)
    scored = []
    for change in changes:
        if not start <= change.changed_at <= end:
            continue
        lead = (end - change.changed_at).total_seconds()
        match = evidence_match(context, change)
        related = matched_terms(context, change)
        if method is ChangeRankingMethod.B1:
            key = (match.tier, -len(related), lead, change.key, change.version or 0)
        else:
            key = (0, 0, lead, change.key, change.version or 0)
        scored.append((key, change, lead, match, related))
    scored.sort(key=lambda item: item[0])
    return [
        RankedChange(rank, change, round(lead, 3), match, related)
        for rank, (_, change, lead, match, related) in enumerate(scored, start=1)
    ]
