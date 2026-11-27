package aiops.target.chat.conversation.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.util.UUID;

/** 계약 {@code CreateConversationRequest}. */
public record CreateConversationRequest(
        @JsonProperty("workspace_id") @NotNull UUID workspaceId,
        @JsonProperty("agent_id") @NotNull UUID agentId,
        @JsonProperty("title") @Size(max = 200) String title) {}
