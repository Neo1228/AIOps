"""승인 게이트 (P8-02): 사람의 승인·거절 1건 (`remediation approve|reject <id>`).

| 결정 | 전이 | 후속 |
| --- | --- | --- |
| 승인 | AWAITING_APPROVAL → EXECUTING (`APPROVED`) | Worker 다음 주기에 조치 실행·확인 |
| 거절 | AWAITING_APPROVAL → PAGED (`REJECTED`) | 사람이 직접 처리 (추가 호출 없음) |

승인 대기 아님·시간 초과 = 거부 (ApprovalError). Worker 시간 초과 처리와 경합 = 상태 조건부 갱신으로 1건만 성공.
"""

from datetime import datetime
from uuid import UUID

from incident_intelligence.remediation.application.ports import RemediationStore
from incident_intelligence.remediation.domain.remediation import Reason, State, Transition


class ApprovalError(ValueError):
    pass


def decide_approval(
    store: RemediationStore, remediation_id: UUID, approve: bool, actor: str, now: datetime, note: str = ""
) -> Transition:
    remediation = store.get(remediation_id)
    if remediation is None:
        raise ApprovalError(f"조치 없음: {remediation_id}")
    if remediation.state is not State.AWAITING_APPROVAL:
        raise ApprovalError(f"승인 대기 아님: {remediation.state}")
    if approve and remediation.approval_deadline is not None and now >= remediation.approval_deadline:
        raise ApprovalError("승인 시간 초과 (사람 호출로 전환 대상)")
    state, reason = (State.EXECUTING, Reason.APPROVED) if approve else (State.PAGED, Reason.REJECTED)
    updated, transition = remediation.to(state, actor, reason, now, {"note": note} if note else {})
    with store.transaction():
        if not store.update(updated, transition, State.AWAITING_APPROVAL):
            raise ApprovalError("상태 변경 경합: 다시 조회")
    return transition
