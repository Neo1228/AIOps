"""그룹 분석 1회 (E1·E2 공용 분석 단위, P5-02·P5-03).

한 트랜잭션: 구성원·근거 조회 → a7 판정(`judge_group`) → 분석 기록·Incident·판정 저장 → (E2) 작업 조건부 완료.

| 방식 | 판정 저장 대상 | 분석 종류 |
| --- | --- | --- |
| SYNC (E1) | 요청 알림 1건 (그룹 맥락은 저장된 구성원 전체) | 매번 FULL |
| QUEUE (E2) | 미판정 구성원 전체 | 그룹 첫 분석 FULL, 이후 후속 알림 ATTACH |

E2 완료 조건부 UPDATE 실패(lease 상실) = LeaseLostError → 저장 전체 롤백 (중복 기록 0).
before_commit: 저장 직후·완료 직전 호출 (장애 주입 지점, `fault_injection`).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from incident_intelligence.alert_processing.application.ports import AlertStore, LeaseLostError
from incident_intelligence.alert_processing.domain.alert import AnalysisKind, AnalysisMode
from incident_intelligence.alert_processing.domain.analysis import AlertIncident, AlertJudgment, GroupAnalysis
from incident_intelligence.alert_processing.domain.group_judgment import MemberVerdict, judge_group
from incident_intelligence.correlation.domain.judgment import Decision
from incident_intelligence.evidence.application.ports import EvidenceRepository


@dataclass(frozen=True)
class AnalysisResult:
    analysis: GroupAnalysis
    judgments: tuple[AlertJudgment, ...]
    incidents: tuple[AlertIncident, ...]


class AnalyzeGroup:
    def __init__(
        self,
        store: AlertStore,
        evidence: EvidenceRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        timer: Callable[[], float] = time.perf_counter,
        new_id: Callable[[], UUID] = uuid4,
        before_commit: Callable[[GroupAnalysis], None] | None = None,
    ) -> None:
        self._store = store
        self._evidence = evidence
        self._clock = clock
        self._timer = timer
        self._new_id = new_id
        self._before_commit = before_commit

    def sync(self, group_key: str, trigger_alert_key: str, worker: str | None = None) -> AnalysisResult:
        """E1: 요청 알림 1건 분석. 같은 알림 재분석도 분석 1회로 기록 (중복 분석 측정 대상)."""
        return self._execute(group_key, AnalysisMode.SYNC, 1, worker, trigger_alert_key)

    def queued(self, group_key: str, owner: str, attempt: int) -> AnalysisResult:
        """E2: 획득한 그룹 작업 분석. lease 상실 시 LeaseLostError (롤백)."""
        return self._execute(group_key, AnalysisMode.QUEUE, attempt, owner, None)

    def _execute(
        self, group_key: str, mode: AnalysisMode, attempt: int, worker: str | None, trigger: str | None
    ) -> AnalysisResult:
        started_at = self._clock()
        started = self._timer()
        with self._store.transaction():
            members = self._store.list_members(group_key)
            evidences = self._evidence.list_events([member.event.event_id for member in members])
            verdict = judge_group(members, evidences)
            judged = self._store.judged_alert_keys(group_key)
            if mode is AnalysisMode.SYNC:
                kind = AnalysisKind.FULL
                targets = [member for member in verdict.members if member.alert_key == trigger]
            else:
                kind = AnalysisKind.ATTACH if self._store.has_full_analysis(group_key) else AnalysisKind.FULL
                targets = [member for member in verdict.members if member.alert_key not in judged]
            analysis_id = self._new_id()
            decided_at = self._clock()
            analysis = GroupAnalysis(
                analysis_id=analysis_id,
                group_key=group_key,
                mode=mode,
                kind=kind,
                attempt=attempt,
                member_count=len(members),
                judged_count=len(targets),
                primary_candidate=verdict.primary.key if verdict.primary else None,
                processing_ms=0.0,
                started_at=started_at,
                finished_at=decided_at,
                trigger_alert_key=trigger,
                worker=worker,
            )
            incidents, judgments = self._link(group_key, analysis_id, targets, decided_at)
            analysis = replace(
                analysis,
                processing_ms=max(0.0, (self._timer() - started) * 1000.0),
                finished_at=self._clock(),
            )
            self._store.add_analysis(analysis)
            stored: list[AlertIncident] = []
            for incident in incidents:
                incident_id = self._store.add_incident(incident)
                if incident_id == incident.incident_id:
                    stored.append(incident)
                else:
                    judgments = [
                        _relink(judgment, incident.incident_id, incident_id) for judgment in judgments
                    ]
            self._store.add_judgments(judgments, keep_existing=mode is AnalysisMode.SYNC)
            if self._before_commit is not None:
                self._before_commit(analysis)
            if mode is AnalysisMode.QUEUE:
                assert worker is not None
                if not self._store.complete_job(group_key, worker, len(judged) + len(targets), self._clock()):
                    raise LeaseLostError(f"{group_key}: lease 상실 ({worker}, attempt {attempt})")
        return AnalysisResult(analysis, tuple(judgments), tuple(stored))

    def _link(
        self, group_key: str, analysis_id: UUID, targets: list[MemberVerdict], now: datetime
    ) -> tuple[list[AlertIncident], list[AlertJudgment]]:
        existing = self._store.group_incidents(group_key)
        created: dict[str, AlertIncident] = {}
        judgments: list[AlertJudgment] = []
        for member in targets:
            root_cause = member.candidate.key if member.candidate else None
            if not member.links_incident:
                decision = Decision.IGNORED if member.ignored else Decision.DEFERRED
                judgments.append(
                    AlertJudgment(
                        member.alert_key, analysis_id, member.fingerprint, decision, None, root_cause, now
                    )
                )
                continue
            if member.fingerprint in existing:
                incident_id, decision = existing[member.fingerprint], Decision.ATTACHED
            elif member.fingerprint in created:
                incident_id, decision = created[member.fingerprint].incident_id, Decision.ATTACHED
            else:
                repeat_of = self._store.find_past_incident(member.fingerprint, group_key)
                incident = AlertIncident(
                    self._new_id(), group_key, member.fingerprint, analysis_id, now, repeat_of
                )
                created[member.fingerprint] = incident
                incident_id = incident.incident_id
                decision = Decision.REPEAT if repeat_of else Decision.NEW
            judgments.append(
                AlertJudgment(
                    member.alert_key, analysis_id, member.fingerprint, decision, incident_id, root_cause, now
                )
            )
        return list(created.values()), judgments


def _relink(judgment: AlertJudgment, created: UUID, existing: UUID) -> AlertJudgment:
    """동시 E1 분석이 같은 그룹·지문 Incident를 먼저 저장한 경우 그 Incident에 연결 (판정 ATTACHED)."""
    if judgment.incident_id != created:
        return judgment
    return AlertJudgment(
        judgment.alert_key,
        judgment.analysis_id,
        judgment.fingerprint,
        Decision.ATTACHED,
        existing,
        judgment.root_cause,
        judgment.judged_at,
    )
