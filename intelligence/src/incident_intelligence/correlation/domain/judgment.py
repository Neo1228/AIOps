"""오류 Event 1건의 반복 판정 (PROJECT.md §5 처리 방식 표)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod
from incident_intelligence.correlation.domain.incident_root_cause import CandidateSelection
from incident_intelligence.evidence.domain.evidence import EventEvidence, EvidenceKind, RootCauseCandidate

EVIDENCE_NOT_COLLECTED = "evidence_not_collected"


class Decision(StrEnum):
    NEW = "NEW"  # 같은 지문의 과거·진행 중 Incident 부재 → 새 Incident
    REPEAT = "REPEAT"  # 종료된 과거 Incident와 같은 지문 → 새 Incident + 과거 연결
    ATTACHED = "ATTACHED"  # 진행 중 Incident와 같은 지문 → 기존 Incident에 연관
    IGNORED = "IGNORED"  # 정책 거절: 분석 대상 아님, Incident 미생성
    DEFERRED = "DEFERRED"  # 판단 보류: 원인 후보 근거 부족(a7), Incident 미생성

    @property
    def creates_no_incident(self) -> bool:
        return self in (Decision.IGNORED, Decision.DEFERRED)

    @property
    def is_reviewable(self) -> bool:
        """담당자 검토 대상: 새 Incident를 만든 판정."""
        return self in (Decision.NEW, Decision.REPEAT)


@dataclass(frozen=True)
class EvidenceRef:
    """판정에 쓴 근거 위치: trace(trace_id·span id 경로) 또는 지표 신호(스냅샷 파일·시계열), 부재 사유."""

    kind: EvidenceKind
    trace_id: str | None = None
    span_ids: tuple[str, ...] = ()
    metric_signals: tuple[str, ...] = ()
    reason: str | None = None

    @classmethod
    def of(cls, evidence: EventEvidence | None) -> "EvidenceRef":
        if evidence is None:
            return cls(EvidenceKind.NONE, reason=EVIDENCE_NOT_COLLECTED)
        signals = tuple(
            f"{signal.location} {signal.series} {signal.value:g}" for signal in evidence.metric_signals
        )
        if evidence.kind is EvidenceKind.TRACE:
            return cls(evidence.kind, evidence.trace_id, evidence.span_ids)
        return cls(evidence.kind, evidence.trace_id, (), signals, evidence.absence_reason)


@dataclass(frozen=True)
class JudgmentEvidence:
    """근거 사용 방식(a7)의 판정 근거 요약. candidate 없음 = 판단 보류 대상.

    candidate = 판정(지문)에 쓴 Incident 단위 후보, event_candidate = Event 근거 자체의 후보,
    selection = Incident 단위 처리 구분(`incident_root_cause`), rule = 원인 후보 규칙 판(없음 = v1, Event 후보 그대로).
    """

    candidate: RootCauseCandidate | None
    ref: EvidenceRef
    event_candidate: RootCauseCandidate | None = None
    selection: CandidateSelection | None = None
    rule: str | None = None


@dataclass(frozen=True)
class Judgment:
    judgment_id: UUID
    event_id: UUID
    method: FingerprintMethod
    fingerprint: str
    decision: Decision
    incident_id: UUID | None
    repeat_of: UUID | None
    processing_ms: float
    judged_at: datetime
    llm_tokens: int = 0
    evidence: JudgmentEvidence | None = None
    match_score: float | None = None  # a4: 전문 검색 1순위 과거 Incident 점수 (Incident 생성 판정만)

    def __post_init__(self) -> None:
        if self.processing_ms < 0:
            raise ValueError("processing_ms는 0 이상")
        if self.llm_tokens < 0:
            raise ValueError("llm_tokens는 0 이상")
        if self.decision.creates_no_incident != (self.incident_id is None):
            raise ValueError("IGNORED·DEFERRED만 incident_id 없음")
        if self.match_score is not None and not self.decision.is_reviewable:
            raise ValueError("match_score는 NEW·REPEAT만 보유")
        if self.decision is Decision.DEFERRED and (
            self.evidence is None or self.evidence.candidate is not None
        ):
            raise ValueError("DEFERRED는 원인 후보 없는 근거 요약 필수")
        if (self.decision is Decision.REPEAT) != (self.repeat_of is not None):
            raise ValueError("REPEAT만 repeat_of 보유")
