"""장애 상관·자동 분류·사람 호출 (P7-02, P8-01). 정책: `monitoring.domain.triage`, 상관: `fault_correlation`.

결정 1건 = 트랜잭션 1개 (결정 저장 후 호출: 감사 기록이 호출의 기준, 호출 전 종료 시 기록만 남음).
같은 대상 재결정 = 저장소 유일 제약으로 무시 (Worker 재시작·동시 실행 멱등). 서명 최초 판단은 단일 분류 실행 기준.
remediate = 조치 단계 연결 (P8-02): 장애 대표는 REMEDIATE로 인계, 호출은 조치 단계 결정.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from incident_intelligence.monitoring.application.ports import TriageStore
from incident_intelligence.monitoring.domain.fault_correlation import (
    Assignment,
    CorrelationSettings,
    FaultMember,
    Placement,
    correlate,
)
from incident_intelligence.monitoring.domain.triage import (
    Action,
    AutomationDecision,
    Reason,
    Stage,
    triage_incident,
)

TRIAGE_ACTOR = "triage"
# 결정된 장애 조회 범위: 상관 window보다 충분히 긴 구간 (구성 알림 onset 기준)
FAULT_HORIZON = timedelta(hours=1)


class TriageIncidents:
    def __init__(
        self,
        store: TriageStore,
        pager: Callable[[AutomationDecision], None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        settings: CorrelationSettings | None = None,
        remediate: bool = False,
    ) -> None:
        self._store = store
        self._pager = pager
        self._clock = clock
        self._settings = settings or CorrelationSettings()
        self._remediate = remediate

    def run(self) -> list[AutomationDecision]:
        now = self._clock()
        snapshot = self._store.triage_snapshot(now - FAULT_HORIZON)
        decided: list[AutomationDecision] = []
        for assignment in correlate(snapshot.pending, snapshot.faults, now, self._settings):
            with self._store.transaction():
                decision = self._decide(assignment)
                if self._store.add_decision(decision):
                    decided.append(decision)
        for decision in decided:
            if decision.pages_human:
                self._pager(decision)
        return decided

    def _decide(self, assignment: Assignment) -> AutomationDecision:
        member = assignment.member
        match assignment.placement:
            case Placement.PRIMARY:
                return self._primary(member)
            case Placement.CORRELATE:
                assert assignment.primary is not None and assignment.primary.incident_id is not None
                return self._decision(
                    member,
                    Action.CORRELATE,
                    Reason.SAME_FAULT,
                    {"report": "same fault", "primary": assignment.primary.subject},
                    correlated_to=assignment.primary.incident_id,
                )
            case Placement.DEFERRED:
                return self._decision(
                    member, Action.PAGE, Reason.DEFERRED, {"report": "insufficient evidence"}
                )

    def _primary(self, member: FaultMember) -> AutomationDecision:
        signature = member.signature
        first = self._store.first_incident_with_signature(signature) if signature else None
        action, reason = triage_incident(first, self._remediate)
        report = {
            Action.PAGE: "new root cause",
            Action.AUTO_CLOSE: "repeat root cause, closed",
            Action.REMEDIATE: "handed to remediation",
        }[action]
        return self._decision(
            member,
            action,
            reason,
            {
                "report": report,
                "detected_at": member.detected_at.isoformat(),
                "root_cause": member.root_cause,
            },
            signature=signature,
            repeat_of=first if action is not Action.PAGE else None,
        )

    def _decision(
        self, member: FaultMember, action: Action, reason: Reason, detail: dict, **fields
    ) -> AutomationDecision:
        return AutomationDecision(
            stage=Stage.TRIAGE,
            subject=member.subject,
            action=action,
            reason=reason.value,
            actor=TRIAGE_ACTOR,
            decided_at=self._clock(),
            incident_id=member.incident_id,
            group_key=member.group_key,
            detail={
                **detail,
                "onset": member.onset.isoformat(),
                "alerts": [a.alert_key for a in member.alerts],
            },
            **fields,
        )
