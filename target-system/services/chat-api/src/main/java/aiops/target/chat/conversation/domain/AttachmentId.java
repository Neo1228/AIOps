package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** 첨부 식별자. */
public record AttachmentId(UUID value) {

    public AttachmentId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static AttachmentId newId() {
        return new AttachmentId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
