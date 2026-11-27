package aiops.target.orchestrator.run.api;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;

/** 계약 {@code CreateAgentRunRequest}. 추가 필드 거절(spring.jackson fail-on-unknown-properties). */
public record CreateAgentRunRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("agent_id") @NotNull UUID agentId,
        @JsonProperty("conversation_id") @NotNull UUID conversationId,
        @JsonProperty("message_id") @NotNull UUID messageId,

        @JsonProperty("input_messages") @NotNull @Size(min = 1, max = 100)
        List<@NotNull @Valid Message> inputMessages) {

    /** 계약 {@code InputMessage}. */
    public record Message(
            @JsonProperty("role") @NotNull MessageRole role,

            @JsonProperty("content") @NotNull @Size(min = 1, max = 8000)
            String content) {}

    AgentRunRequest toDomain() {
        return new AgentRunRequest(
                new WorkspaceId(workspaceId),
                new AgentId(agentId),
                new ConversationId(conversationId),
                new MessageId(messageId),
                inputMessages.stream()
                        .map(message -> new InputMessage(message.role(), message.content()))
                        .toList());
    }
}
