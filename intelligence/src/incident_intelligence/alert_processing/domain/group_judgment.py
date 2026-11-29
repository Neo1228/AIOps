"""그룹 1개의 a7 판정 (분석 단위). `classify` a7 규칙(`incident_root_cause`, `a7-v2`)을 실행 대신 그룹에 적용.

| 조건 | 판정 |
| --- | --- |
| 정책 거절 | IGNORED |
| 원인 후보 없음 (근거 NONE·미수집, Incident 단위 근거 충돌) | DEFERRED |
| 그 밖 | a7 지문별 Incident 연결 (NEW·REPEAT·ATTACHED는 저장소 상태로 결정, `AnalyzeGroup`) |
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from incident_intelligence.correlation.domain.fingerprint import FingerprintMethod, fingerprint
from incident_intelligence.correlation.domain.incident_root_cause import incident_root_cause
from incident_intelligence.evidence.domain.evidence import EventEvidence, RootCauseCandidate
from incident_intelligence.ingestion.domain.event import ErrorCategory, Event


@dataclass(frozen=True)
class GroupMember:
    alert_key: str
    event: Event


@dataclass(frozen=True)
class MemberVerdict:
    """구성원 1건의 a7 지문과 Incident 연결 여부. links_incident False = IGNORED 또는 DEFERRED."""

    alert_key: str
    fingerprint: str
    candidate: RootCauseCandidate | None
    ignored: bool

    @property
    def links_incident(self) -> bool:
        return not self.ignored and self.candidate is not None


@dataclass(frozen=True)
class GroupVerdict:
    primary: RootCauseCandidate | None
    members: tuple[MemberVerdict, ...]


def judge_group(members: Sequence[GroupMember], evidences: Mapping[UUID, EventEvidence]) -> GroupVerdict:
    """구성원 순서: 발생 시각, 알림 키 오름차순 (처리 순서와 무관한 결정성)."""
    ordered = sorted(members, key=lambda member: (member.event.observed_at, member.alert_key))
    root = incident_root_cause(
        (member.event.observed_at, evidences[member.event.event_id])
        for member in ordered
        if member.event.category is not ErrorCategory.POLICY_REJECTION and member.event.event_id in evidences
    )
    verdicts: list[MemberVerdict] = []
    for member in ordered:
        evidence = evidences.get(member.event.event_id)
        ignored = member.event.category is ErrorCategory.POLICY_REJECTION
        candidate = evidence.candidate if evidence is not None else None
        if not ignored:
            candidate, _ = root.resolve(evidence)
        verdicts.append(
            MemberVerdict(
                member.alert_key,
                fingerprint(member.event, FingerprintMethod.A7, candidate),
                candidate,
                ignored,
            )
        )
    return GroupVerdict(root.primary, tuple(verdicts))
