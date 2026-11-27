package aiops.target.usage.reservation.domain;

import java.util.Objects;
import java.util.UUID;

/** 예약 대상 Agent Run 식별자 (agent-orchestrator 소유 리소스의 참조). */
public record AgentRunId(UUID value) {

    public AgentRunId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
