package aiops.target.chat.conversation.infrastructure;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;
import java.util.UUID;

/** agent-orchestrator 계약 본문 매핑 (contracts/http/agent-orchestrator.openapi.yaml). 필요한 필드만 보유. */
final class AgentRunBodies {

    private AgentRunBodies() {}

    /** 계약 {@code CreateAgentRunRequest}. */
    record CreateAgentRunRequest(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("agent_id") UUID agentId,
            @JsonProperty("conversation_id") UUID conversationId,
            @JsonProperty("message_id") UUID messageId,
            @JsonProperty("input_messages") List<InputMessage> inputMessages) {}

    /** 계약 {@code InputMessage}. */
    record InputMessage(
            @JsonProperty("role") String role,
            @JsonProperty("content") String content) {}

    /** 계약 {@code AgentRun}: 응답 해석에 쓰는 필드. */
    record AgentRun(
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("status") String status,
            @JsonProperty("incomplete_reason") String incompleteReason,
            @JsonProperty("output") Output output) {}

    /** 계약 {@code AgentRunOutput}. */
    record Output(@JsonProperty("content") String content) {}

    /** 계약 {@code ProblemDetail}: 응답 해석에 쓰는 필드. */
    record ProblemDetail(
            @JsonProperty("code") String code,
            @JsonProperty("instance") String instance) {}
}
