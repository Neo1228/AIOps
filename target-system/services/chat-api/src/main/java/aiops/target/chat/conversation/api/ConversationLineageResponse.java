package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.application.ConversationForkService;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** 대화 분기 계보: 부모 1건, 자식 목록. */
public record ConversationLineageResponse(
        @JsonProperty("conversation_id") UUID conversationId, Parent parent, List<Child> children) {

    public record Parent(
            @JsonProperty("conversation_id") UUID conversationId,
            @JsonProperty("through_message_id") UUID throughMessageId) {}

    public record Child(
            @JsonProperty("conversation_id") UUID conversationId,
            @JsonProperty("through_message_id") UUID throughMessageId,
            @JsonProperty("created_at") Instant createdAt) {}

    static ConversationLineageResponse from(UUID conversationId, ConversationForkService.ConversationLineage lineage) {
        return new ConversationLineageResponse(
                conversationId,
                lineage.parent()
                        .map(fork -> new Parent(
                                fork.parentConversationId().value(),
                                fork.throughMessageId().value()))
                        .orElse(null),
                lineage.children().stream()
                        .map(fork -> new Child(
                                fork.childConversationId().value(),
                                fork.throughMessageId().value(),
                                fork.createdAt()))
                        .toList());
    }
}
