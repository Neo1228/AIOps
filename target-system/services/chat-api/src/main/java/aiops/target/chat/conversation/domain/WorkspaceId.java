package aiops.target.chat.conversation.domain;

import java.util.Objects;
import java.util.UUID;

/** 워크스페이스 식별자 (쿼터·과금 단위). */
public record WorkspaceId(UUID value) {

    public WorkspaceId {
        Objects.requireNonNull(value, "value must not be null");
    }

    public static WorkspaceId newId() {
        return new WorkspaceId(UUID.randomUUID());
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
