package aiops.target.chat.conversation.domain;

import java.util.Set;

/**
 * 메시지 상태. 전이 표의 유일한 정의 위치.
 *
 * <p>근거: docs/architecture/target-system.md §5 Message. 사용자 메시지는 생성 시 {@code ACCEPTED}(종료), 어시스턴트 메시지는
 * {@code IN_PROGRESS → COMPLETED | FAILED | OUTCOME_UNKNOWN}. {@code OUTCOME_UNKNOWN}은 하위 응답 시간 초과로 Run 결과를 알 수 없는
 * 상태, 대사(reconciliation)로 {@code COMPLETED | FAILED} 확정 (AgentRun과 같은 모양).
 */
public enum MessageStatus {
    ACCEPTED,
    IN_PROGRESS,
    OUTCOME_UNKNOWN,
    COMPLETED,
    FAILED;

    /** 허용되는 다음 상태. 종료 상태는 빈 집합. */
    public Set<MessageStatus> allowedNext() {
        return switch (this) {
            case IN_PROGRESS -> Set.of(OUTCOME_UNKNOWN, COMPLETED, FAILED);
            case OUTCOME_UNKNOWN -> Set.of(COMPLETED, FAILED);
            case ACCEPTED, COMPLETED, FAILED -> Set.of();
        };
    }

    public boolean isTerminal() {
        return allowedNext().isEmpty();
    }

    public boolean canTransitionTo(MessageStatus next) {
        return allowedNext().contains(next);
    }
}
