package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.UUID;

/** 대화 식별자 (chat-api 소유). */
public record ConversationId(UUID value) {

    public ConversationId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
