package aiops.target.chat.conversation.domain;

import java.io.Serial;
import java.util.Objects;
import java.util.Optional;

/** Agent Run 호출의 하위 시스템 장애. 메시지는 증상만 기재 (하위 서비스 이름 미포함). */
public final class AgentOrchestratorFailedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final DownstreamFailure failure;
    private final transient AgentRunId runId;

    public AgentOrchestratorFailedException(
            DownstreamFailure failure, Optional<AgentRunId> runId, String symptom, Throwable cause) {
        super(symptom, cause);
        this.failure = Objects.requireNonNull(failure, "failure must not be null");
        this.runId = Objects.requireNonNull(runId, "runId must not be null").orElse(null);
    }

    public DownstreamFailure failure() {
        return failure;
    }

    /** 실패한 Run. Run 생성 이전 실패·응답 미수신이면 빈 값. */
    public Optional<AgentRunId> runId() {
        return Optional.ofNullable(runId);
    }
}
