package aiops.target.chat.conversation.application;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** 대화 내보내기 문서. */
public record ConversationExportResponse(
        String format,
        @JsonProperty("exported_at") Instant exportedAt,
        Conversation conversation,
        List<Message> messages,
        List<Attachment> attachments,
        Summary summary) {

    public static final String FORMAT = "aiops.conversation.v1";

    public record Conversation(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("agent_id") UUID agentId,
            String title,
            @JsonProperty("created_at") Instant createdAt) {}

    public record Message(
            @JsonProperty("message_id") UUID messageId,
            String role,
            String status,
            String content,
            @JsonProperty("created_at") Instant createdAt,
            @JsonProperty("completed_at") Instant completedAt) {}

    public record Attachment(
            String filename,
            @JsonProperty("media_type") String mediaType,
            String content,
            @JsonProperty("created_at") Instant createdAt) {}

    public record Summary(
            String content,
            @JsonProperty("through_message_id") UUID throughMessageId,
            @JsonProperty("updated_at") Instant updatedAt,
            String generator,
            @JsonProperty("prompt_version") int promptVersion) {}
}
