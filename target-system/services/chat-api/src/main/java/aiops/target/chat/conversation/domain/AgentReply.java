package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** 종료된 Agent Run(COMPLETED·INCOMPLETE)의 출력. */
public record AgentReply(AgentRunId runId, String content) {

    public AgentReply {
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(content, "content must not be null");
    }
}
