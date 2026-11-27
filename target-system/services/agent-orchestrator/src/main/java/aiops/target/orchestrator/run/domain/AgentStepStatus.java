package aiops.target.orchestrator.run.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.util.Set;

/**
 * Agent Step 상태. 전이 표의 유일한 정의 위치.
 *
 * <p>재시도 시 기존 스텝의 상태 복귀 없이 새 스텝 생성.
 */
public enum AgentStepStatus {
    IN_PROGRESS,
    COMPLETED,
    FAILED,
    TIMED_OUT;

    private static final String ENTITY = "AgentStep";

    /** 허용되는 다음 상태. 종료 상태는 빈 집합. */
    public Set<AgentStepStatus> allowedNext() {
        return switch (this) {
            case IN_PROGRESS -> Set.of(COMPLETED, FAILED, TIMED_OUT);
            case COMPLETED, FAILED, TIMED_OUT -> Set.of();
        };
    }

    public boolean isTerminal() {
        return allowedNext().isEmpty();
    }

    public boolean canTransitionTo(AgentStepStatus next) {
        return allowedNext().contains(next);
    }

    /**
     * 전이 표 검사. 표 밖 전이면 {@link IllegalStatusTransitionException}.
     *
     * @return 검사를 통과한 다음 상태
     */
    public AgentStepStatus requireTransitionTo(AgentStepStatus next) {
        if (!canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, this, next);
        }
        return next;
    }
}
