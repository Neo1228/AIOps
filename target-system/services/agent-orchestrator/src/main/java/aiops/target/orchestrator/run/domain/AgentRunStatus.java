package aiops.target.orchestrator.run.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.util.Set;

/**
 * Agent Run 상태 (오케스트레이션 사가의 상태). 전이 표의 유일한 정의 위치.
 *
 * <p>근거: docs/architecture/target-system.md §5 AgentRun 상태도.
 */
public enum AgentRunStatus {
    QUEUED,
    QUOTA_RESERVED,
    IN_PROGRESS,
    OUTCOME_UNKNOWN,
    COMPLETED,
    FAILED,
    /** max_steps 초과 종료. 사유는 incomplete_reason, 보상은 실제 사용량 capture. */
    INCOMPLETE,
    REJECTED,
    CANCELLED;

    private static final String ENTITY = "AgentRun";

    /** 허용되는 다음 상태. 종료 상태는 빈 집합. */
    public Set<AgentRunStatus> allowedNext() {
        return switch (this) {
            case QUEUED -> Set.of(QUOTA_RESERVED, REJECTED, FAILED, CANCELLED);
            case QUOTA_RESERVED -> Set.of(IN_PROGRESS, CANCELLED, FAILED);
            // IN_PROGRESS → IN_PROGRESS: 스텝 추가 (상태도의 자기 전이)
            case IN_PROGRESS -> Set.of(IN_PROGRESS, COMPLETED, FAILED, INCOMPLETE, OUTCOME_UNKNOWN, CANCELLED);
            case OUTCOME_UNKNOWN -> Set.of(COMPLETED, FAILED);
            case COMPLETED, FAILED, INCOMPLETE, REJECTED, CANCELLED -> Set.of();
        };
    }

    public boolean isTerminal() {
        return allowedNext().isEmpty();
    }

    public boolean canTransitionTo(AgentRunStatus next) {
        return allowedNext().contains(next);
    }

    /**
     * 전이 표 검사. 표 밖 전이면 {@link IllegalStatusTransitionException}.
     *
     * @return 검사를 통과한 다음 상태
     */
    public AgentRunStatus requireTransitionTo(AgentRunStatus next) {
        if (!canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, this, next);
        }
        return next;
    }
}
