package aiops.target.chat.conversation.domain;

import java.time.Instant;
import java.util.Objects;

/** 대화 분기 계보: child가 parent의 throughMessageId까지 복제됐다. */
public record ConversationFork(
        ConversationId childConversationId,
        ConversationId parentConversationId,
        MessageId throughMessageId,
        Instant createdAt) {

    public ConversationFork {
        Objects.requireNonNull(childConversationId, "childConversationId must not be null");
        Objects.requireNonNull(parentConversationId, "parentConversationId must not be null");
        Objects.requireNonNull(throughMessageId, "throughMessageId must not be null");
        Objects.requireNonNull(createdAt, "createdAt must not be null");
    }
}
