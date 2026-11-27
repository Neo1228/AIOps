package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.Conversation;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/** 계약 {@code Conversation}. */
public record ConversationResponse(
        @JsonProperty("conversation_id") UUID conversationId,
        @JsonProperty("workspace_id") UUID workspaceId,
        @JsonProperty("agent_id") UUID agentId,
        @JsonProperty("title") String title,
        @JsonProperty("created_at") Instant createdAt) {

    static ConversationResponse from(Conversation conversation) {
        return new ConversationResponse(
                conversation.id().value(),
                conversation.workspaceId().value(),
                conversation.agentId().value(),
                conversation.title().orElse(null),
                conversation.createdAt());
    }
}
