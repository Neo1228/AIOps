"""운영 지식 (P6-01, PROJECT.md §8.2 Episodic·Procedural Memory, §8.3 승인된 지식만 활성).

| 종류 | 내용 | 원인 서비스 |
| --- | --- | --- |
| EPISODE | 과거 Incident 서명 + 확정 원인(서비스·메커니즘) + 인용 근거 종류·요약 | 포함 (정답 재생) |
| STRATEGY | 원인 확정에 쓰인 근거를 낸 도구 순서 + 적용 조건(오류 유형, 지표 신호 종류, trace 유무) | 미포함 |
| REFUTATION | 근거 검증에서 기각된 가설(서비스·메커니즘) + 기각 사유 + 반박 근거 종류 | 기각 서비스만 |

- 버전: 같은 (종류, 키)의 내용이 달라지면 새 버전(1부터). 같은 내용 재추출 = 출처 Investigation만 추가(CANDIDATE일 때)
- 상태: CANDIDATE → APPROVED | REJECTED, APPROVED → REJECTED(철회). 조회 대상 = (종류, 키)별 최신 APPROVED 버전
- 서명 유사도: 오류 유형 같음 + 연산 단어 1개 이상 공유 = 유사, 점수 = 연산 단어 Jaccard + a2 지문 단어 Jaccard (0~2).
  PostgreSQL 저장소는 같은 규칙을 SQL 배열 연산으로 계산 (`similarity`와 같은 결과)
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import SEPARATOR
from incident_intelligence.investigation.domain.context import InvestigationContext
from incident_intelligence.investigation.domain.knowledge_hint import (
    EPISODE,
    REFUTATION,
    STRATEGY,
    KnowledgeHint,
)

# a7 지문 = a2 지문 + 이 표지 + 원인 후보 (correlation 지문 규칙)
ROOT_CAUSE_MARKER = f"{SEPARATOR}root_cause="
# 서명 단어에서 제외: HTTP 메서드, 경로 버전(v1), 정규화 자리표시(<num> 등) → 모든 연산·메시지에 공통인 단어
STOP_TOKENS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "num", "hex", "uuid", "time"}
)
VERSION_TOKEN = re.compile(r"^v\d+$")
TOKEN = re.compile(r"[a-z][a-z0-9]+")
# STRATEGY 허용 필드: 서비스 이름을 담을 필드 없음 (정답 재생과 전략 재사용 구분, PROJECT.md §8.4)
STRATEGY_FIELDS = frozenset({"tool_order", "applies_when", "cited_evidence_kinds"})
APPLIES_WHEN_FIELDS = frozenset({"error_type", "metric_signal_kinds", "has_trace", "candidate_selection"})


class KnowledgeKind(StrEnum):
    EPISODE = EPISODE
    STRATEGY = STRATEGY
    REFUTATION = REFUTATION


class KnowledgeStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"

    def can_transition(self, target: "KnowledgeStatus") -> bool:
        return target in REVIEW_TRANSITIONS.get(self, frozenset())


REVIEW_TRANSITIONS: Mapping[KnowledgeStatus, frozenset[KnowledgeStatus]] = MappingProxyType(
    {
        KnowledgeStatus.CANDIDATE: frozenset({KnowledgeStatus.APPROVED, KnowledgeStatus.REJECTED}),
        KnowledgeStatus.APPROVED: frozenset({KnowledgeStatus.REJECTED}),
    }
)


class InvalidReviewError(ValueError):
    pass


def tokens(text: str) -> tuple[str, ...]:
    """서명 단어: 소문자 영숫자 단어(2자 이상), 공통 단어 제외, 정렬·중복 제거."""
    found = {
        token
        for token in TOKEN.findall(text.lower())
        if token not in STOP_TOKENS and not VERSION_TOKEN.match(token)
    }
    return tuple(sorted(found))


def jaccard(left: tuple[str, ...], right: tuple[str, ...]) -> float:
    union = set(left) | set(right)
    return len(set(left) & set(right)) / len(union) if union else 0.0


@dataclass(frozen=True)
class IncidentSignature:
    """Incident 서명: a2 지문(a7 지문의 원인 후보 부분 제외) + a7-v2 규칙 기반 원인 후보(서비스·연산·오류 유형)."""

    fingerprint: str
    service: str
    operation: str
    error_type: str

    def __post_init__(self) -> None:
        if not self.service or not self.operation or not self.error_type:
            raise ValueError("서명의 service·operation·error_type 필수")

    @property
    def key(self) -> str:
        return f"{self.fingerprint} # {self.service} {self.operation} {self.error_type}"

    @property
    def fingerprint_tokens(self) -> tuple[str, ...]:
        return tokens(self.fingerprint)

    @property
    def operation_tokens(self) -> tuple[str, ...]:
        return tokens(self.operation)

    @classmethod
    def from_context(cls, context: InvestigationContext) -> "IncidentSignature | None":
        """원인 후보 없는 Context = 서명 없음 (지식 추출·조회 대상 아님)."""
        candidate = context.root_cause_candidate
        if candidate is None:
            return None
        return cls(
            context.fingerprint.split(ROOT_CAUSE_MARKER, 1)[0],
            candidate.service,
            candidate.operation,
            candidate.error_type,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "fingerprint": self.fingerprint,
            "service": self.service,
            "operation": self.operation,
            "error_type": self.error_type,
        }


def similarity(stored: IncidentSignature, query: IncidentSignature) -> float | None:
    """None = 유사 아님 (오류 유형 다름 또는 연산 단어 공유 0). 값 = 연산 단어 Jaccard + 지문 단어 Jaccard."""
    if stored.error_type != query.error_type:
        return None
    if not set(stored.operation_tokens) & set(query.operation_tokens):
        return None
    return round(
        jaccard(stored.operation_tokens, query.operation_tokens)
        + jaccard(stored.fingerprint_tokens, query.fingerprint_tokens),
        6,
    )


@dataclass(frozen=True)
class SourceInvestigation:
    """지식 후보의 출처 Investigation (검토 근거: 출처 실행·Incident·확정 원인)."""

    investigation_id: UUID
    run_id: str
    incident_id: UUID
    incident_started_at: datetime
    label: str
    root_cause_service: str | None


def content_hash(kind: KnowledgeKind, key: str, content: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        {"kind": kind.value, "key": key, "content": content}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class KnowledgeEntry:
    knowledge_id: UUID
    kind: KnowledgeKind
    key: str
    version: int
    status: KnowledgeStatus
    signature: IncidentSignature
    content: Mapping[str, Any]
    sources: tuple[SourceInvestigation, ...]
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if not self.key:
            raise ValueError("key 필수")
        if self.version < 1:
            raise ValueError("version ≥ 1")
        if self.kind is KnowledgeKind.STRATEGY and (
            set(self.content) != STRATEGY_FIELDS
            or not set(self.content["applies_when"]) <= APPLIES_WHEN_FIELDS
        ):
            raise ValueError("STRATEGY 내용은 도구 순서·적용 조건·근거 종류만 (서비스 이름 필드 금지)")

    @property
    def content_hash(self) -> str:
        return content_hash(self.kind, self.key, self.content)

    @property
    def claim_service(self) -> str | None:
        """지식이 주장하는 서비스: EPISODE = 과거 원인, REFUTATION = 기각 서비스(원인 아님), STRATEGY = 없음."""
        match self.kind:
            case KnowledgeKind.EPISODE:
                return str(self.content["root_cause"]["service"])
            case KnowledgeKind.REFUTATION:
                return str(self.content["rejected_hypothesis"]["service"])
        return None

    def reviewed(self, outcome: KnowledgeStatus, now: datetime) -> "KnowledgeEntry":
        if not self.status.can_transition(outcome):
            raise InvalidReviewError(f"{self.knowledge_id}: {self.status} → {outcome} 전이 불가")
        return replace(self, status=outcome, updated_at=now)

    def hint(self, score: float) -> KnowledgeHint:
        """Planner 주입 형태 (지식 ID 제외). STRATEGY는 서비스 이름 없이 도구 순서·조건만."""
        content = self.content
        prompt: dict[str, Any]
        match self.kind:
            case KnowledgeKind.EPISODE:
                prompt = {
                    "kind": "past_incident",
                    "operation": self.signature.operation,
                    "error_type": self.signature.error_type,
                    "past_root_cause": dict(content["root_cause"]),
                    "cited_evidence_kinds": list(content["cited_evidence_kinds"]),
                    "evidence_summaries": list(content["evidence_summaries"]),
                }
            case KnowledgeKind.STRATEGY:
                prompt = {
                    "kind": "investigation_strategy",
                    "tool_order": list(content["tool_order"]),
                    "applies_when": dict(content["applies_when"]),
                    "cited_evidence_kinds": list(content["cited_evidence_kinds"]),
                }
            case KnowledgeKind.REFUTATION:
                prompt = {
                    "kind": "rejected_hypothesis",
                    **dict(content["rejected_hypothesis"]),
                    "rejected_because": content["reason"],
                    "evidence_kinds": list(content["evidence_kinds"]),
                }
        claim = self.claim_service
        return KnowledgeHint(
            knowledge_id=str(self.knowledge_id),
            kind=self.kind.value,
            version=self.version,
            prompt=prompt,
            services=(claim,) if claim else (),
            tool_order=tuple(content["tool_order"]) if self.kind is KnowledgeKind.STRATEGY else (),
            similarity=score,
        )


@dataclass(frozen=True)
class KnowledgeReview:
    """승인·기각 기록 1건 (담당자 또는 검토 대역, PROJECT.md §8.3 2·6단계)."""

    knowledge_id: UUID
    version: int
    from_status: KnowledgeStatus
    to_status: KnowledgeStatus
    reviewer: str
    reason: str
    reviewed_at: datetime

    def __post_init__(self) -> None:
        if not self.reviewer:
            raise ValueError("reviewer 필수")
        if not self.from_status.can_transition(self.to_status):
            raise InvalidReviewError(f"{self.from_status} → {self.to_status} 전이 불가")
