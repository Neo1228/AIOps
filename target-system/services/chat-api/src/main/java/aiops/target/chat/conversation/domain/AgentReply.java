package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** 종료된 Agent Run(COMPLETED·INCOMPLETE)의 출력. */
public record AgentReply(AgentRunId runId, String content, MessageError error) {

    public AgentReply {
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(content, "content must not be null");
    }

    public static AgentReply completed(AgentRunId runId, String content) {
        return new AgentReply(runId, content, null);
    }

    /** 출력 없이 종료된 Run(단계 한도 초과): 메시지는 FAILED로 저장, HTTP는 201 유지. */
    public static AgentReply incomplete(AgentRunId runId, String reason) {
        String guidance = "MAX_STEPS_EXCEEDED".equals(reason)
                ? "agent step limit exceeded; split the request into smaller parts and retry"
                : "agent run incomplete: " + reason + "; adjust the request and retry";
        return new AgentReply(runId, "", MessageError.of(MessageErrorCode.AGENT_RUN_INCOMPLETE, guidance));
    }
}
