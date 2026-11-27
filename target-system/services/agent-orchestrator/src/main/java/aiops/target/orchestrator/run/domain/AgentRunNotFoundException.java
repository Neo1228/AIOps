package aiops.target.orchestrator.run.domain;

import java.io.Serial;

/** 존재하지 않는 Agent Run. 정책 거절(AGENT_RUN_NOT_FOUND). */
public final class AgentRunNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient AgentRunId runId;

    public AgentRunNotFoundException(AgentRunId runId) {
        super("agent run " + runId + " not found");
        this.runId = runId;
    }

    public AgentRunId runId() {
        return runId;
    }
}
