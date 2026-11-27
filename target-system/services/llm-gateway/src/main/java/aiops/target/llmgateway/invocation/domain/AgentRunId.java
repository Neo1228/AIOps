package aiops.target.llmgateway.invocation.domain;

import java.util.Objects;
import java.util.UUID;

/** 모델 호출을 요청한 Agent Run 식별자 (agent-orchestrator 소유). */
public record AgentRunId(UUID value) {

    public AgentRunId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
