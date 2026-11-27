package aiops.target.orchestrator.run.api;

import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import java.io.Serial;
import java.util.Objects;

/**
 * 생성 요청의 Run이 201 대상 상태(COMPLETED·INCOMPLETE·CANCELLED) 밖에서 종료. Run 오류로 Problem 응답 결정 (REJECTED → 하위 거절
 * 코드, FAILED·OUTCOME_UNKNOWN → UPSTREAM_TIMEOUT·UPSTREAM_UNAVAILABLE·INTERNAL_ERROR).
 */
public final class AgentRunNotSucceededException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient AgentRunId runId;
    private final transient ErrorDetail error;

    AgentRunNotSucceededException(AgentRun run) {
        super("agent run " + run.id() + " ended with status " + run.status());
        this.runId = run.id();
        this.error = run.error().orElse(new ErrorDetail(ErrorDetail.INTERNAL_ERROR, "internal error"));
        Objects.requireNonNull(runId, "runId must not be null");
    }

    public AgentRunId runId() {
        return runId;
    }

    /** Run 기록 오류. */
    public ErrorDetail error() {
        return error;
    }
}
