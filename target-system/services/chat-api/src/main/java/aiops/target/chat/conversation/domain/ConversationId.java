package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** 대화 식별자. */
public record ConversationId(UUID value) {

    public ConversationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static ConversationId newId() {
        return new ConversationId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
