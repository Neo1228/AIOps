package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.UUID;

/** Agent Step 식별자. */
public record AgentStepId(UUID value) {

    public AgentStepId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static AgentStepId newId() {
        return new AgentStepId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
