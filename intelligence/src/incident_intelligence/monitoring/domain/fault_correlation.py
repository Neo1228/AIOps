"""장애 상관 (P8-01): 같은 장애의 Incident·판단 보류 알림 그룹 → 장애 1건 (대표 Incident 1개).

규칙 기반, LLM 미사용 (AGENTS.md R5). 서비스·장애 이름 없는 일반 규칙 (R4). EXP-0013: 신호·서비스별 그룹 10개 → 같은 장애 Incident 10건.

| 항목 | 규칙 |
| --- | --- |
| 구성원 | 분류 전 Incident(원인 후보 있음) 또는 판단 보류 알림 그룹. onset = 구성 알림 최초 onset |
| 시간 겹침 | 구성원 onset ∈ [장애 최초 onset − window, 장애 최근 onset + window] |
| 경로 겹침 | Incident: 서비스 집합(이상 서비스 ∪ 근거 trace 경로 서비스 ∪ 원인 서비스) 교집합 존재 |
| 판단 보류 그룹 | 근거 경로 없음 → 시간 겹침만 (원인 미상 이상 = 진행 중 장애의 영향으로 간주, 따로 호출 안 함) |
| 진행 중 장애 우선 | 기존 장애와 겹치는 구성원 → CORRELATE. 장애 최근 onset = max(구성원 onset, 조치 활동 시각: 진행 중 = 지금, 종료 = 종료 시각) → 조치 직후 2차 증상 포함 |
| 해소된 장애 | 조치 확인 완료(VERIFIED)로 닫힌 장애는 대표 서명의 근거 등급보다 강한 다른 서명 구성원을 받지 않음 → 새 장애 (EXP-0095: 자기 해소로 닫힌 장애가 직후 시작한 다른 장애를 흡수해 미조치) |
| 새 장애 | 남은 Incident의 겹침 연결 요소 1개 = 장애 1건. 요소 최초 감지 후 `settle` 경과 시 결정 (동시 감지 Incident 대기) |
| 대표 | 근거 순위 최고 서명: 포화 신호 지지 수 → 오류·timeout 근거 수 → 전체 지지 수 (USE 순서), 동률 = 이른 onset → 그 서명의 가장 이른 Incident. 결정 후 늦게 도착한 근거는 `Fault.lead`(조치 계획 기준)에 반영 |
| 원인 서명 | 원인 후보 서비스 + 연산 (오류 유형 제외) |

한계: 공통 진입 서비스(엣지)가 모든 trace 경로에 포함 → 같은 시간대의 서로 다른 장애는 1건으로 묶일 수 있음.
조치 단계의 확인(신호 정상화)이 묶인 신호 전부를 확인 → 다른 장애가 섞이면 확인 실패 → 사람 호출로 노출.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from incident_intelligence.monitoring.domain.triage import deferred_subject, incident_subject
from incident_intelligence.ontology.domain.evidence_ranking import evidence_ranking
from incident_intelligence.ontology.domain.standard import standard_ontology

DEFAULT_WINDOW = timedelta(seconds=60)
EVIDENCE_RANKING = evidence_ranking(
    standard_ontology()
)  # 근거 등급 = 온톨로지 신호 계열·오류 유형 (ADR-0078)


def parse_root_cause(key: str | None) -> tuple[str, str, str] | None:
    """원인 후보 키 `서비스 연산 오류유형` → (서비스, 연산, 오류 유형). 서비스·오류 유형은 공백 없음, 연산은 공백 가능."""
    parts = (key or "").split(" ")
    if len(parts) < 3:
        return None
    return parts[0], " ".join(parts[1:-1]), parts[-1]


def signature_of(root_cause: str | None) -> str | None:
    parsed = parse_root_cause(root_cause)
    return f"{parsed[0]} {parsed[1]}" if parsed else None


def root_service_of(root_cause: str | None) -> str | None:
    parsed = parse_root_cause(root_cause)
    return parsed[0] if parsed else None


@dataclass(frozen=True)
class AlertRef:
    """장애 구성 알림 1건: 감지 신호와 알림 판정 원인 후보 (판단 보류 = None)."""

    alert_key: str
    signal: str
    service: str
    onset: datetime
    threshold: float | None = None
    root_cause: str | None = None


@dataclass(frozen=True)
class FaultMember:
    """분류 대상 1건: Incident(incident_id 있음) 또는 판단 보류 그룹."""

    subject: str
    group_key: str
    detected_at: datetime
    alerts: tuple[AlertRef, ...]
    incident_id: UUID | None = None
    root_cause: str | None = None
    path_services: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.alerts:
            raise ValueError("구성원은 알림 1건 이상")

    @property
    def onset(self) -> datetime:
        return min(alert.onset for alert in self.alerts)

    @property
    def last_onset(self) -> datetime:
        return max(alert.onset for alert in self.alerts)

    @property
    def signature(self) -> str | None:
        return signature_of(self.root_cause)

    @property
    def services(self) -> frozenset[str]:
        root = root_service_of(self.root_cause)
        return frozenset(
            {alert.service for alert in self.alerts} | self.path_services | ({root} if root else set())
        )


@dataclass(frozen=True)
class Fault:
    """결정된 장애 1건: 대표 Incident + CORRELATE 구성원. action·reason = 대표의 분류 결정."""

    primary: FaultMember
    members: tuple[FaultMember, ...]
    action: str | None = None
    reason: str | None = None
    active_until: datetime | None = (
        None  # 조치 진행 중 = 현재 시각, 조치 종료 = 종료 시각 (상관 시간 범위 연장)
    )
    resolved: bool = False  # 조치 확인 완료(VERIFIED): 더 강한 다른 서명 근거는 이 장애에 합치지 않음

    @property
    def lead(self) -> FaultMember:
        """현재 구성원 기준 원인 대표 (늦게 도착한 강한 근거 반영, 조치 계획 기준)."""
        return choose_primary(self.members)

    @property
    def incident_id(self) -> UUID:
        assert self.primary.incident_id is not None
        return self.primary.incident_id

    @property
    def signature(self) -> str | None:
        return self.primary.signature

    @property
    def root_service(self) -> str | None:
        return root_service_of(self.primary.root_cause)

    @property
    def alerts(self) -> tuple[AlertRef, ...]:
        seen: dict[str, AlertRef] = {}
        for member in self.members:
            for alert in member.alerts:
                seen.setdefault(alert.alert_key, alert)
        return tuple(sorted(seen.values(), key=lambda alert: (alert.onset, alert.alert_key)))


class Placement(StrEnum):
    PRIMARY = "PRIMARY"  # 새 장애 대표
    CORRELATE = "CORRELATE"  # 기존·새 장애에 연결
    DEFERRED = "DEFERRED"  # 겹치는 장애 없는 판단 보류 그룹 (사람 호출)


@dataclass(frozen=True)
class Assignment:
    member: FaultMember
    placement: Placement
    primary: FaultMember | None = None  # CORRELATE 대상 장애 대표


@dataclass(frozen=True)
class CorrelationSettings:
    window: timedelta = DEFAULT_WINDOW
    settle: timedelta = timedelta(0)


@dataclass
class _Cluster:
    members: list[FaultMember] = field(default_factory=list)
    primary: FaultMember | None = None
    active_until: datetime | None = None
    resolved: bool = False

    @property
    def first_onset(self) -> datetime:
        return min(member.onset for member in self.members)

    @property
    def last_onset(self) -> datetime:
        last = max(member.last_onset for member in self.members)
        return max(last, self.active_until) if self.active_until else last

    @property
    def services(self) -> frozenset[str]:
        return frozenset().union(*(member.services for member in self.members))

    def accepts(self, member: FaultMember, window: timedelta) -> bool:
        if not self.first_onset - window <= member.onset <= self.last_onset + window:
            return False
        if self.resolved and outranks_lead(member, self.members):
            return False
        return member.incident_id is None or bool(member.services & self.services)


def _linked(a: FaultMember, b: FaultMember, window: timedelta) -> bool:
    return abs(a.onset - b.onset) <= window and bool(a.services & b.services)


def _components(members: Sequence[FaultMember], window: timedelta) -> list[list[FaultMember]]:
    parent = list(range(len(members)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(members)):
        for j in range(i + 1, len(members)):
            if _linked(members[i], members[j], window):
                parent[find(j)] = find(i)
    groups: dict[int, list[FaultMember]] = {}
    for index, member in enumerate(members):
        groups.setdefault(find(index), []).append(member)
    return sorted(groups.values(), key=lambda group: min((m.onset, m.subject) for m in group))


def evidence_class(alert: AlertRef) -> int:
    """근거 강도 순서 (USE method: 포화 → 오류 → 지연). 포화 신호 알림 2, 오류·timeout 근거 1, 지연 근거만 0, 후보 없음 −1."""
    parsed = parse_root_cause(alert.root_cause)
    if parsed is None:
        return -1
    return EVIDENCE_RANKING.classify(alert.signal, parsed[2])


def signature_rank(signature: str, alerts: Sequence[AlertRef]) -> tuple[int, int, int]:
    """서명 지지 알림의 (포화 수, 오류 수, 전체 수). 클수록 강한 근거."""
    support = [alert for alert in alerts if signature_of(alert.root_cause) == signature]
    classes = [evidence_class(alert) for alert in support]
    return classes.count(2), classes.count(1), len(support)


def lead_evidence_class(members: Sequence[FaultMember]) -> tuple[str | None, int]:
    """현재 구성원 기준 대표 서명과 그 서명 지지 알림의 최고 근거 등급 (대표 없음 = (None, −1))."""
    if not any(member.signature for member in members):
        return None, -1
    signature = choose_primary(members).signature
    alerts = [alert for member in members for alert in member.alerts]
    return signature, max(
        (evidence_class(alert) for alert in alerts if signature_of(alert.root_cause) == signature),
        default=-1,
    )


def outranks_lead(member: FaultMember, members: Sequence[FaultMember]) -> bool:
    """구성원이 기존 장애의 대표와 다른 서명이면서 더 강한 근거 등급(포화 > 오류 > 지연)을 가짐.

    해소된 장애가 직후 시작한 다른 원인을 2차 증상으로 흡수하지 않기 위한 조건. 같은 등급 이하(지연 잔여·후속 증상)는 합침.
    """
    lead_signature, lead_class = lead_evidence_class(members)
    if lead_signature is None or member.signature is None or member.signature == lead_signature:
        return False
    own = [
        evidence_class(alert) for alert in member.alerts if signature_of(alert.root_cause) == member.signature
    ]
    return max(own) > lead_class


def ranked_signatures(members: Sequence[FaultMember]) -> list[str]:
    """원인 서명 후보 순위 (근거 순위 높은 순): 포화 신호 지지 → 오류 근거 → 전체 지지 수, 동률 이른 onset → 서명 이름.

    `choose_primary`의 선택 기준 그대로의 전체 순서 (1위 = 대표 서명). 후보 서명 없음 = 빈 목록.
    """
    incidents = [member for member in members if member.signature is not None]
    if not incidents:
        return []
    alerts = [alert for member in members for alert in member.alerts]

    def score(signature: str) -> tuple[int, int, int, float, str]:
        saturation, errors, support = signature_rank(signature, alerts)
        first = min(member.onset for member in incidents if member.signature == signature).timestamp()
        return (-saturation, -errors, -support, first, signature)

    return sorted({member.signature for member in incidents if member.signature}, key=score)


def choose_primary(members: Sequence[FaultMember]) -> FaultMember:
    """대표 = 근거 순위 최고 서명(포화 신호 지지 → 오류 근거 → 전체 지지 수, 동률 이른 onset)의 가장 이른 Incident.

    포화 우선 근거: 자원 포화 지점이 오류·지연 전파보다 원인 쪽 (USE method, `metric.py` 신호 우선순위와 같은 순서).
    호출 측 오류만 있는 trace(피호출 span 미완료·누락)의 호출 측 오귀속 방지 (EXP-0014 1차 시험).
    """
    ranked = ranked_signatures(members)
    if not ranked:
        raise ValueError("원인 후보 있는 Incident 필요")
    best = ranked[0]
    return min((member for member in members if member.signature == best), key=lambda m: (m.onset, m.subject))


def correlate(
    pending: Sequence[FaultMember],
    faults: Sequence[Fault],
    now: datetime,
    settings: CorrelationSettings = CorrelationSettings(),
) -> list[Assignment]:
    """분류 전 구성원 배정. 결과 순서: 기존 장애 연결 → 새 장애(대표, 구성원) → 판단 보류 그룹."""
    window, settle = settings.window, settings.settle
    clusters = [
        _Cluster(list(fault.members), fault.primary, fault.active_until, fault.resolved) for fault in faults
    ]
    assignments: list[Assignment] = []
    rest: list[FaultMember] = []
    for member in sorted(pending, key=lambda m: (m.onset, m.subject)):
        target = next((cluster for cluster in clusters if cluster.accepts(member, window)), None)
        if target is None:
            rest.append(member)
            continue
        assignments.append(Assignment(member, Placement.CORRELATE, target.primary))
        target.members.append(member)
    held: list[_Cluster] = []
    for group in _components([m for m in rest if m.incident_id is not None], window):
        cluster = _Cluster(list(group))
        if min(member.detected_at for member in group) > now - settle:
            held.append(cluster)
            continue
        primary = choose_primary(group)
        cluster.primary = primary
        clusters.append(cluster)
        assignments.append(Assignment(primary, Placement.PRIMARY))
        assignments.extend(
            Assignment(member, Placement.CORRELATE, primary) for member in group if member is not primary
        )
    for member in (m for m in rest if m.incident_id is None):
        target = next((cluster for cluster in clusters if cluster.accepts(member, window)), None)
        if target is not None:
            assignments.append(Assignment(member, Placement.CORRELATE, target.primary))
            target.members.append(member)
        elif member.detected_at <= now - settle and not any(c.accepts(member, window) for c in held):
            assignments.append(Assignment(member, Placement.DEFERRED))
    return assignments


@dataclass(frozen=True)
class JudgedAlert:
    """판정된 알림 1건 (구성원 구성 입력). incident_id 없음 = 판단 보류."""

    alert: AlertRef
    group_key: str
    judged_at: datetime
    incident_id: UUID | None = None
    incident_detected_at: datetime | None = None
    path_services: frozenset[str] = frozenset()


def members_of(rows: Sequence[JudgedAlert]) -> list[FaultMember]:
    """Incident별·판단 보류 그룹별 구성원. Incident 원인 = 가장 이른 판정의 원인 후보 (P7 분류와 같은 기준)."""
    incidents: dict[UUID, list[JudgedAlert]] = {}
    deferred: dict[str, list[JudgedAlert]] = {}
    for row in rows:
        if row.incident_id is not None:
            incidents.setdefault(row.incident_id, []).append(row)
        else:
            deferred.setdefault(row.group_key, []).append(row)
    members = []
    for incident_id, items in incidents.items():
        first = min(items, key=lambda row: (row.judged_at, row.alert.alert_key))
        members.append(
            FaultMember(
                subject=incident_subject(incident_id),
                group_key=first.group_key,
                detected_at=first.incident_detected_at or first.judged_at,
                alerts=tuple(row.alert for row in items),
                incident_id=incident_id,
                root_cause=first.alert.root_cause,
                path_services=frozenset().union(*(row.path_services for row in items)),
            )
        )
    for group_key, items in deferred.items():
        members.append(
            FaultMember(
                subject=deferred_subject(group_key),
                group_key=group_key,
                detected_at=min(row.judged_at for row in items),
                alerts=tuple(row.alert for row in items),
            )
        )
    return sorted(members, key=lambda member: (member.detected_at, member.subject))


@dataclass(frozen=True)
class TriageRecord:
    """저장된 분류 결정 요약 (장애 재구성 입력)."""

    subject: str
    action: str
    reason: str
    incident_id: UUID | None = None
    correlated_to: UUID | None = None


FAULT_PRIMARY_ACTIONS = frozenset({"PAGE", "AUTO_CLOSE", "REMEDIATE"})


def assemble(
    members: Sequence[FaultMember],
    records: Sequence[TriageRecord],
    activity: Mapping[UUID, datetime] | None = None,
    resolved: Collection[UUID] = (),
) -> tuple[tuple[FaultMember, ...], tuple[Fault, ...]]:
    """구성원 + 분류 결정 → (분류 전 구성원, 결정된 장애). 조회 범위 밖 대표의 장애는 제외.

    activity = 대표별 조치 활동 시각, resolved = 조치 확인 완료(VERIFIED) 대표 Incident."""
    by_subject = {member.subject: member for member in members}
    decided = {record.subject: record for record in records}
    pending = tuple(member for member in members if member.subject not in decided)
    joined: dict[UUID, list[FaultMember]] = {}
    for record in records:
        if record.correlated_to is not None and record.subject in by_subject:
            joined.setdefault(record.correlated_to, []).append(by_subject[record.subject])
    faults = []
    for record in records:
        primary = by_subject.get(record.subject)
        if record.action not in FAULT_PRIMARY_ACTIONS or record.incident_id is None or primary is None:
            continue
        members_of = (primary, *joined.get(record.incident_id, ()))
        active = (activity or {}).get(record.incident_id)
        faults.append(
            Fault(primary, members_of, record.action, record.reason, active, record.incident_id in resolved)
        )
    return pending, tuple(faults)
