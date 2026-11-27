package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** 에이전트 정의 식별자 (agent-orchestrator 소유). */
public record AgentId(UUID value) {

    public AgentId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static AgentId newId() {
        return new AgentId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
