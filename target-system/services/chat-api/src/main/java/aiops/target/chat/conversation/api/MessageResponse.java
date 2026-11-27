package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.domain.AgentRunId;
import aiops.target.chat.conversation.domain.Message;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.UUID;

/**
 * 계약 {@code Message}. content는 어시스턴트 IN_PROGRESS·FAILED·OUTCOME_UNKNOWN에서 null, error는 FAILED·OUTCOME_UNKNOWN 전용
 * (HTTP 상태는 응답 본문에 미포함).
 */
public record MessageResponse(
        @JsonProperty("message_id") UUID messageId,
        @JsonProperty("conversation_id") UUID conversationId,
        @JsonProperty("role") MessageRole role,
        @JsonProperty("status") MessageStatus status,
        @JsonProperty("content") String content,
        @JsonProperty("run_id") UUID runId,
        @JsonProperty("error") ErrorDetail error,
        @JsonProperty("created_at") Instant createdAt,
        @JsonProperty("completed_at") Instant completedAt) {

    /** 계약 {@code ErrorDetail}. */
    public record ErrorDetail(
            @JsonProperty("code") String code,
            @JsonProperty("message") String message) {}

    static MessageResponse from(Message message) {
        return new MessageResponse(
                message.id().value(),
                message.conversationId().value(),
                message.role(),
                message.status(),
                message.content().orElse(null),
                message.runId().map(AgentRunId::value).orElse(null),
                message.error()
                        .map(e -> new ErrorDetail(e.code().name(), e.message()))
                        .orElse(null),
                message.createdAt(),
                message.completedAt().orElse(null));
    }
}
