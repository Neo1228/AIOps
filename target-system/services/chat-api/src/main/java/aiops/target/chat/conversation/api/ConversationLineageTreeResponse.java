package aiops.target.chat.conversation.api;

import aiops.target.chat.conversation.application.ConversationForkService.LineageTree;
import aiops.target.chat.conversation.domain.ConversationFork;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

/** 분기 트리: 조상과 모든 자손. */
public record ConversationLineageTreeResponse(
        @JsonProperty("conversation_id") UUID conversationId, List<Node> ancestors, List<Node> descendants) {

    public record Node(
            @JsonProperty("conversation_id") UUID conversationId,
            @JsonProperty("parent_conversation_id") UUID parentConversationId,
            @JsonProperty("through_message_id") UUID throughMessageId,
            @JsonProperty("created_at") Instant createdAt) {}

    static ConversationLineageTreeResponse from(UUID conversationId, LineageTree tree) {
        return new ConversationLineageTreeResponse(conversationId, nodes(tree.ancestors()), nodes(tree.descendants()));
    }

    private static List<Node> nodes(List<ConversationFork> forks) {
        return forks.stream()
                .map(fork -> new Node(
                        fork.childConversationId().value(),
                        fork.parentConversationId().value(),
                        fork.throughMessageId().value(),
                        fork.createdAt()))
                .toList();
    }
}
