package aiops.target.chat.conversation.domain;

import java.io.Serial;
import java.util.Objects;
import java.util.Optional;

/** 하위 정책 거절 (Agent Run 거절). 엣지 응답에 같은 코드 전달. */
public final class AgentRunRejectedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final AgentRunRejection rejection;
    private final transient AgentRunId runId;

    public AgentRunRejectedException(AgentRunRejection rejection, Optional<AgentRunId> runId, String symptom) {
        super(symptom);
        this.rejection = Objects.requireNonNull(rejection, "rejection must not be null");
        this.runId = Objects.requireNonNull(runId, "runId must not be null").orElse(null);
    }

    public AgentRunRejection rejection() {
        return rejection;
    }

    /** 거절된 Run. Run 생성 이전 거절이면 빈 값. */
    public Optional<AgentRunId> runId() {
        return Optional.ofNullable(runId);
    }
}
