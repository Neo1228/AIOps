package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** 메시지 식별자. */
public record MessageId(UUID value) {

    public MessageId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static MessageId newId() {
        return new MessageId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
