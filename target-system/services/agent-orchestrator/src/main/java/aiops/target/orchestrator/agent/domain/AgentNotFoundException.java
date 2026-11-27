package aiops.target.orchestrator.agent.domain;

import aiops.target.shared.kernel.AgentId;
import java.io.Serial;

/** 등록되지 않은 에이전트 식별자. 정책 거절(AGENT_NOT_FOUND). */
public final class AgentNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient AgentId agentId;

    public AgentNotFoundException(AgentId agentId) {
        super("agent " + agentId + " not found");
        this.agentId = agentId;
    }

    public AgentId agentId() {
        return agentId;
    }
}
