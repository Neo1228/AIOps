"""조치 자동화 1주기 (P8-02): 인계 장애 → runbook 선택·자율도 결정 → 승인 대기·실행 → 확인 → 되돌림·호출.

`monitor work` 루프에서 분류(`TriageIncidents`) 직후 호출. 단계마다 차단 대기 없음 (확인은 주기마다 1회 조회).

| 단계 | 규칙 |
| --- | --- |
| 계획 | 장애 원인 서비스·감지 신호 → 목록 순서 첫 일치 runbook(적용 조건 확인) → 등급 = min(runbook, 근거 상한) → 초기 상태 |
| 확인 대상 | 장애 구성 알림의 (신호, 서비스, 감지 임계) 전부 (계획 시점) |
| 승인 시간 초과 | AWAITING_APPROVAL이 approval_deadline 경과 → PAGED |
| 실행 | 실행 선점(started_at) 후 조치 1회 (최대 1회: 선점 후 비정상 종료 시 재실행 없음, 확인 단계로 진행) |
| 확인 | 확인 대상 전부 현재 값 < 감지 임계 → VERIFIED. NaN·값 없음 = 정상 아님. verify_deadline 경과 → 되돌림(있으면) → PAGED |
| 호출 | PAGED 진입(거절 제외)·승인 요청 → notify (저장 후) |
"""

import math
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from incident_intelligence.monitoring.domain.fault_correlation import Fault
from incident_intelligence.remediation.application.ports import ActionRunner, RemediationStore, SignalProbe
from incident_intelligence.remediation.domain.policy import Novelty, autonomy, confidence_of
from incident_intelligence.remediation.domain.remediation import (
    Reason,
    Remediation,
    State,
    Target,
    Transition,
    initial_state,
    proposal_reason,
)
from incident_intelligence.remediation.domain.runbook import Catalog, Runbook

REMEDIATION_ACTOR = "remediation"
DEFAULT_APPROVAL_TIMEOUT = timedelta(minutes=5)
REPEAT_REASON = "REPEAT_SIGNATURE"


def targets_of(fault: Fault) -> tuple[Target, ...]:
    seen: dict[tuple[str, str], Target] = {}
    for alert in fault.alerts:
        if alert.threshold is not None and math.isfinite(alert.threshold):
            seen.setdefault(
                (alert.signal, alert.service), Target(alert.signal, alert.service, alert.threshold)
            )
    return tuple(seen.values())


class RunRemediation:
    def __init__(
        self,
        store: RemediationStore,
        catalog: Catalog,
        runner: ActionRunner,
        probe: SignalProbe,
        notify: Callable[[Remediation, Transition], None],
        approval_timeout: timedelta = DEFAULT_APPROVAL_TIMEOUT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._runner = runner
        self._probe = probe
        self._notify = notify
        self._approval_timeout = approval_timeout
        self._clock = clock
        self._new_id = new_id

    def run(self) -> list[Transition]:
        done: list[Transition] = []
        for fault in self._store.handed_off_faults():
            done += self._plan(fault)
        for remediation in self._store.active():
            done += self._advance(remediation)
        return done

    # --- 계획 ---

    def _select(self, fault: Fault) -> Runbook | None:
        for runbook in self._catalog.candidates(fault.root_service, {alert.signal for alert in fault.alerts}):
            if runbook.check is None:
                return runbook
            try:
                if self._runner.check(runbook.check):
                    return runbook
            except (OSError, ValueError):
                continue  # 적용 조건 확인 실패 = 적용 불가 (다음 runbook)
        return None

    def _plan(self, fault: Fault) -> list[Transition]:
        now = self._clock()
        runbook = self._select(fault)
        novelty = Novelty.REPEAT if fault.reason == REPEAT_REASON else Novelty.NEW
        confidence = confidence_of(fault.root_service, fault.alerts)
        runbook_level = runbook.autonomy if runbook else None
        level = autonomy(runbook_level, confidence, novelty)
        proposed = Remediation(
            remediation_id=self._new_id(),
            incident_id=fault.incident_id,
            signature=fault.signature,
            root_service=fault.root_service,
            runbook=runbook.name if runbook else None,
            runbook_level=runbook_level,
            level=level,
            confidence=confidence,
            novelty=novelty,
            state=State.PROPOSED,
            proposed_at=now,
            targets=targets_of(fault),
        )
        created = Transition(
            proposed.remediation_id,
            None,
            State.PROPOSED,
            REMEDIATION_ACTOR,
            Reason.PROPOSED,
            now,
            {
                "root_cause": fault.primary.root_cause,
                "alerts": [alert.alert_key for alert in fault.alerts],
                "action": runbook.action.describe() if runbook else None,
                "blast_radius": runbook.blast_radius if runbook else None,
                "reversible": runbook.reversible if runbook else None,
            },
        )
        state = initial_state(level)
        changes = (
            {"approval_deadline": now + self._approval_timeout} if state is State.AWAITING_APPROVAL else {}
        )
        remediation, moved = proposed.to(
            state, REMEDIATION_ACTOR, proposal_reason(level, runbook_level, confidence), now, **changes
        )
        with self._store.transaction():
            if not self._store.add(remediation, [created, moved]):
                return []
        self._announce(remediation, moved)
        return [created, moved]

    # --- 진행 ---

    def _advance(self, remediation: Remediation) -> list[Transition]:
        now = self._clock()
        if remediation.state is State.AWAITING_APPROVAL:
            assert remediation.approval_deadline is not None
            if now < remediation.approval_deadline:
                return []
            return self._move(remediation, State.PAGED, Reason.APPROVAL_TIMEOUT, {})
        if remediation.state is not State.EXECUTING:
            return []
        if remediation.started_at is None:
            return self._start(remediation)
        return self._verify(remediation)

    def _start(self, remediation: Remediation) -> list[Transition]:
        now = self._clock()
        runbook = self._catalog.get(remediation.runbook or "")
        claimed = replace(
            remediation, started_at=now, verify_deadline=now + timedelta(seconds=runbook.verify_seconds)
        )
        with self._store.transaction():
            if not self._store.claim_start(claimed):
                return []
        result = self._runner.run(runbook.action, {})
        detail = {"step": runbook.action.describe(), "ok": result.ok, "result": result.detail}
        if result.saved:
            claimed = replace(claimed, saved=dict(result.saved))
            with self._store.transaction():
                self._store.save_rollback_input(claimed.remediation_id, claimed.saved)
        if not result.ok:
            return self._move(claimed, State.PAGED, Reason.ACTION_FAILED, detail)
        note = claimed.note(REMEDIATION_ACTOR, Reason.ACTION_EXECUTED, self._clock(), detail)
        with self._store.transaction():
            self._store.update(claimed, note, State.EXECUTING)
        return [note]

    def _verify(self, remediation: Remediation) -> list[Transition]:
        now = self._clock()
        abnormal = self._abnormal(remediation)
        if abnormal is None:  # 조회 실패: 다음 주기 재확인 (시간 초과 판단은 계속)
            abnormal = [
                {"signal": target.signal, "service": target.service} for target in remediation.targets
            ]
        elif not abnormal and remediation.targets:
            return self._move(
                remediation, State.VERIFIED, Reason.SIGNALS_NORMAL, {"targets": len(remediation.targets)}
            )
        assert remediation.verify_deadline is not None
        if now < remediation.verify_deadline:
            return []
        detail = {"abnormal": abnormal}
        runbook = self._catalog.get(remediation.runbook or "")
        if runbook.rollback is None:
            return self._move(
                remediation, State.PAGED, Reason.VERIFICATION_FAILED, {**detail, "rollback": None}
            )
        result = self._runner.run(runbook.rollback, remediation.saved)
        rollback = {"step": runbook.rollback.describe(), "ok": result.ok, "result": result.detail}
        moved = self._move(
            remediation, State.ROLLED_BACK, Reason.ROLLBACK_EXECUTED, {**detail, "rollback": rollback}
        )
        if not moved:
            return []
        current = replace(remediation, state=State.ROLLED_BACK, reason=Reason.ROLLBACK_EXECUTED)
        return moved + self._move(current, State.PAGED, Reason.VERIFICATION_FAILED, detail)

    def _abnormal(self, remediation: Remediation) -> list[dict] | None:
        try:
            values = {
                signal: self._probe.current(signal) for signal in {t.signal for t in remediation.targets}
            }
        except (OSError, ValueError):
            return None
        abnormal = []
        for target in remediation.targets:
            value = values[target.signal].get(target.service)
            if value is None or math.isnan(value) or value >= target.threshold:
                finite = value if value is not None and math.isfinite(value) else None
                abnormal.append(
                    {
                        "signal": target.signal,
                        "service": target.service,
                        "value": finite,
                        "threshold": target.threshold,
                    }
                )
        return abnormal

    # --- 공통 ---

    def _move(self, remediation: Remediation, state: State, reason: Reason, detail: dict) -> list[Transition]:
        updated, transition = remediation.to(state, REMEDIATION_ACTOR, reason, self._clock(), detail)
        with self._store.transaction():
            if not self._store.update(updated, transition, remediation.state):
                return []
        self._announce(updated, transition)
        return [transition]

    def _announce(self, remediation: Remediation, transition: Transition) -> None:
        if transition.pages_human or transition.requests_approval:
            self._notify(remediation, transition)
