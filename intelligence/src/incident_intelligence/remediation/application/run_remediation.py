"""조치 자동화 1주기 (P8-02): 인계 장애 → runbook 선택·자율도 결정 → 승인 대기·실행 → 확인 → 되돌림·호출.

`monitor work` 루프에서 분류(`TriageIncidents`) 직후 호출. 단계마다 차단 대기 없음 (확인은 주기마다 1회 조회).

| 단계 | 규칙 |
| --- | --- |
| 계획 | 원인 대표 = 현재 구성원 기준 재선정(`Fault.lead`). 근거 부족이거나 대표 서명의 포화 근거가 없으면 대표 감지 후 `evidence_window`까지 보류(후속 알림·강한 근거 대기). 원인 서비스·감지 신호 → 목록 순서 첫 일치 runbook(적용 조건 확인) → 등급 = min(runbook, 근거 상한) → 초기 상태 |
| 신규·반복 | 같은 원인 서명의 이전 장애(조치 기록·분류 결정) 존재 = 반복 |
| 확인 대상 | 장애 구성 알림의 (신호, 서비스, 감지 임계) 전부 (계획 시점) |
| 승인 시간 초과 | AWAITING_APPROVAL이 approval_deadline 경과 → PAGED |
| 실행 | 실행 선점(started_at) 후 조치 1회 (최대 1회: 선점 후 비정상 종료 시 재실행 없음, 확인 단계로 진행) |
| 확인 | 확인 대상 전부 현재 값 < 감지 임계 → VERIFIED. NaN·값 없음 = 정상 아님. verify_deadline 경과 → 되돌림(있으면) → PAGED |
| 호출 | PAGED 진입(거절 제외)·승인 요청 → notify (저장 후) |
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from incident_intelligence.monitoring.domain.fault_correlation import (
    AlertRef,
    Fault,
    evidence_class,
    root_service_of,
    signature_of,
)
from incident_intelligence.remediation.application.ports import ActionRunner, RemediationStore, SignalProbe
from incident_intelligence.remediation.domain.policy import Confidence, Novelty, autonomy, confidence_of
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
# 근거 부족 장애의 계획 보류 상한: 같은 장애 후속 알림(포화 신호 등)이 늦게 도착.
# EXP-0032: 상관 정착 지연 64초(대표 감지 → 포화 2번째 알림 편입) 관측 → 90초로 상향
DEFAULT_EVIDENCE_WINDOW = timedelta(seconds=90)
# 조치 없는 원인의 자기 해소 확인 상한: 지연 지표 창(60초)이 비워질 때까지 재확인 (EXP-0019)
DEFAULT_RESOLUTION_WINDOW = timedelta(seconds=120)


def targets_of(fault: Fault, verify_signals: frozenset[str] = frozenset()) -> tuple[Target, ...]:
    seen: dict[tuple[str, str], Target] = {}
    for alert in fault.alerts:
        if verify_signals and alert.signal not in verify_signals:
            continue
        if alert.threshold is not None and math.isfinite(alert.threshold):
            seen.setdefault(
                (alert.signal, alert.service), Target(alert.signal, alert.service, alert.threshold)
            )
    return tuple(seen.values())


def _lead_evidence(signature: str, alerts: Sequence[AlertRef]) -> int:
    """대표 서명 지지 알림의 최고 근거 등급 (포화 2, 오류 1, 지연 0)."""
    return max(
        (evidence_class(alert) for alert in alerts if signature_of(alert.root_cause) == signature),
        default=-1,
    )


class RunRemediation:
    def __init__(
        self,
        store: RemediationStore,
        catalog: Catalog,
        runner: ActionRunner,
        probe: SignalProbe,
        notify: Callable[[Remediation, Transition], None],
        approval_timeout: timedelta = DEFAULT_APPROVAL_TIMEOUT,
        evidence_window: timedelta = DEFAULT_EVIDENCE_WINDOW,
        resolution_window: timedelta = DEFAULT_RESOLUTION_WINDOW,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._runner = runner
        self._probe = probe
        self._notify = notify
        self._approval_timeout = approval_timeout
        self._evidence_window = evidence_window
        self._resolution_window = resolution_window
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

    def _select(self, root_service: str | None, signals: set[str]) -> Runbook | None:
        for runbook in self._catalog.candidates(root_service, signals):
            if runbook.check is None:
                return runbook
            try:
                if self._runner.check(runbook.check):
                    return runbook
            except (OSError, ValueError):
                continue  # 적용 조건 확인 실패 = 적용 불가 (다음 runbook)
        return None

    def _signals_normal(self, targets: Sequence[Target]) -> bool:
        """대상 신호 전부 감지 임계 미만 = 조치 없이 정상화 (확인 불가·값 없음 = 정상 아님)."""
        if not targets:
            return False
        for target in targets:
            value = self._probe.current(target.signal).get(target.service)
            if value is None or math.isnan(value) or value >= target.threshold:
                return False
        return True

    def _plan(self, fault: Fault) -> list[Transition]:
        now = self._clock()
        lead = fault.lead
        signature, root_service = lead.signature, root_service_of(lead.root_cause)
        confidence = confidence_of(signature, fault.alerts)
        if confidence is Confidence.INSUFFICIENT and now < fault.primary.detected_at + self._evidence_window:
            return []  # 근거 누적 대기 (같은 장애의 후속 알림 상관)
        if (
            signature is not None
            and _lead_evidence(signature, fault.alerts) < 2
            and now < fault.primary.detected_at + self._evidence_window
        ):
            return []  # 포화 근거 없는 대표: 포화 근거 도착 대기 (USE 순서, 지연·호출 측 오류 선점 방지)
        runbook = self._select(root_service, {alert.signal for alert in fault.alerts})
        seen = signature is not None and self._store.signature_seen(signature, fault.incident_id)
        novelty = Novelty.REPEAT if seen else Novelty.NEW
        runbook_level = runbook.autonomy if runbook else None
        fingerprint = runbook.fingerprint() if runbook else None
        latest = self._store.runbook_latest(runbook.name, signature) if runbook and signature else None
        verified_now = bool(latest and latest[0] == "VERIFIED" and latest[1] == fingerprint)
        level = autonomy(
            runbook_level,
            confidence,
            novelty,
            verified_now,
            requires_approval=runbook.requires_approval if runbook else True,
            reversible=runbook.reversible if runbook else False,
            blast_radius=runbook.blast_radius if runbook else "",
            has_history=latest is not None,
        )
        proposed = Remediation(
            remediation_id=self._new_id(),
            incident_id=fault.incident_id,
            signature=signature,
            root_service=root_service,
            runbook=runbook.name if runbook else None,
            runbook_level=runbook_level,
            level=level,
            confidence=confidence,
            novelty=novelty,
            state=State.PROPOSED,
            proposed_at=now,
            targets=targets_of(fault, runbook.verify_signals if runbook else frozenset()),
            runbook_fingerprint=fingerprint,
        )
        created = Transition(
            proposed.remediation_id,
            None,
            State.PROPOSED,
            REMEDIATION_ACTOR,
            Reason.PROPOSED,
            now,
            {
                "root_cause": lead.root_cause,
                "triage_root_cause": fault.primary.root_cause,
                "alerts": [alert.alert_key for alert in fault.alerts],
                "action": ", ".join(step.describe() for step in runbook.actions) if runbook else None,
                "blast_radius": runbook.blast_radius if runbook else None,
                "reversible": runbook.reversible if runbook else None,
            },
        )
        state = initial_state(level)
        reason = proposal_reason(level, runbook_level, confidence)
        changes: dict[str, object] = (
            {"approval_deadline": now + self._approval_timeout} if state is State.AWAITING_APPROVAL else {}
        )
        if runbook is None:
            if self._signals_normal(proposed.targets):
                state, reason = State.VERIFIED, Reason.SIGNALS_NORMAL  # 자기 해소: 호출 없이 확인 완료
                changes = {}
            elif now < fault.primary.detected_at + self._resolution_window:
                return []  # 지표 창이 비워질 때까지 자기 해소 재확인 (호출 전)
        remediation, moved = proposed.to(state, REMEDIATION_ACTOR, reason, now, **changes)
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
        saved: dict[str, str] = {}
        results = []
        for step in runbook.actions:
            result = self._runner.run(step, saved)
            saved.update(result.saved)
            results.append({"step": step.describe(), "ok": result.ok, "result": result.detail})
            if not result.ok:
                break
        detail = {"steps": results, "ok": all(item["ok"] for item in results)}
        if saved:
            claimed = replace(claimed, saved=saved)
            with self._store.transaction():
                self._store.save_rollback_input(claimed.remediation_id, claimed.saved)
        if not detail["ok"]:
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
        steps = []
        for step in reversed(runbook.rollback):
            result = self._runner.run(step, remediation.saved)
            steps.append({"step": step.describe(), "ok": result.ok, "result": result.detail})
        rollback = {"steps": steps, "ok": all(item["ok"] for item in steps)}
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
