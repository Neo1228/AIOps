package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** Agent Run 식별자 (agent-orchestrator 소유). */
public record AgentRunId(UUID value) {

    public AgentRunId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static AgentRunId newId() {
        return new AgentRunId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
