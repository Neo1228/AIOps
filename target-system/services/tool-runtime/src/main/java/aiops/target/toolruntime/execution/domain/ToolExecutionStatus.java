package aiops.target.toolruntime.execution.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.util.Set;

/**
 * 툴 실행 상태. 계약 {@code InvocationStatus}(llm-gateway ModelInvocation 공용). 전이 표의 유일한 정의 위치.
 *
 * <p>근거: docs/architecture/target-system.md §5 {@code IN_PROGRESS → COMPLETED | FAILED | TIMED_OUT}.
 */
public enum ToolExecutionStatus {
    IN_PROGRESS,
    COMPLETED,
    FAILED,
    TIMED_OUT;

    private static final String ENTITY = "ToolExecution";

    /** 허용되는 다음 상태. 종료 상태는 빈 집합. */
    public Set<ToolExecutionStatus> allowedNext() {
        return switch (this) {
            case IN_PROGRESS -> Set.of(COMPLETED, FAILED, TIMED_OUT);
            case COMPLETED, FAILED, TIMED_OUT -> Set.of();
        };
    }

    public boolean isTerminal() {
        return allowedNext().isEmpty();
    }

    /**
     * 전이 표 검사. 표 밖 전이면 {@link IllegalStatusTransitionException}.
     *
     * @return 검사를 통과한 다음 상태
     */
    public ToolExecutionStatus requireTransitionTo(ToolExecutionStatus next) {
        if (!allowedNext().contains(next)) {
            throw new IllegalStatusTransitionException(ENTITY, this, next);
        }
        return next;
    }
}
