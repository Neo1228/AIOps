"""Incident 자동 분류와 사람 호출 (P7-02). 정책: `monitoring.domain.triage`.

결정 1건 = 트랜잭션 1개 (결정 저장 후 호출: 감사 기록이 호출의 기준, 호출 전 종료 시 기록만 남음).
같은 대상 재결정 = 저장소 유일 제약으로 무시 (Worker 재시작·동시 실행 멱등). 서명 최초 판단은 단일 분류 실행 기준.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from incident_intelligence.monitoring.application.ports import DeferredGroup, IncidentSummary, TriageStore
from incident_intelligence.monitoring.domain.triage import (
    Action,
    AutomationDecision,
    Reason,
    Stage,
    deferred_subject,
    incident_subject,
    triage_incident,
)

TRIAGE_ACTOR = "triage"


class TriageIncidents:
    def __init__(
        self,
        store: TriageStore,
        pager: Callable[[AutomationDecision], None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._pager = pager
        self._clock = clock

    def run(self) -> list[AutomationDecision]:
        decided: list[AutomationDecision] = []
        for incident in self._store.undecided_incidents():
            with self._store.transaction():
                decision = self._incident(incident)
                if self._store.add_decision(decision):
                    decided.append(decision)
        for group in self._store.undecided_deferred_groups():
            with self._store.transaction():
                decision = self._deferred(group)
                if self._store.add_decision(decision):
                    decided.append(decision)
        for decision in decided:
            if decision.pages_human:
                self._pager(decision)
        return decided

    def _incident(self, incident: IncidentSummary) -> AutomationDecision:
        signature = incident.root_cause
        first = self._store.first_incident_with_signature(signature) if signature else None
        action, reason = triage_incident(first) if signature else (Action.PAGE, Reason.DEFERRED)
        return AutomationDecision(
            stage=Stage.TRIAGE,
            subject=incident_subject(incident.incident_id),
            action=action,
            reason=reason.value,
            actor=TRIAGE_ACTOR,
            decided_at=self._clock(),
            incident_id=incident.incident_id,
            group_key=incident.group_key,
            signature=signature,
            repeat_of=first if action is Action.AUTO_CLOSE else None,
            detail={
                "report": "new root cause" if action is Action.PAGE else "repeat root cause, closed",
                "fingerprint": incident.fingerprint,
                "detected_at": incident.detected_at.isoformat(),
                "alerts": list(incident.alert_keys),
            },
        )

    def _deferred(self, group: DeferredGroup) -> AutomationDecision:
        return AutomationDecision(
            stage=Stage.TRIAGE,
            subject=deferred_subject(group.group_key),
            action=Action.PAGE,
            reason=Reason.DEFERRED.value,
            actor=TRIAGE_ACTOR,
            decided_at=self._clock(),
            group_key=group.group_key,
            detail={"report": "insufficient evidence", "alerts": list(group.alert_keys)},
        )
