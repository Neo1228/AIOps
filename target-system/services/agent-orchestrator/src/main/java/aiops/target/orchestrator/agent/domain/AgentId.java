package aiops.target.orchestrator.agent.domain;

import java.util.Objects;
import java.util.UUID;

/** 에이전트 정의 식별자. */
public record AgentId(UUID value) {

    public AgentId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
