package aiops.target.orchestrator.run.domain;

import java.util.Objects;
import java.util.UUID;

/** Run을 시작한 사용자 메시지 식별자 (chat-api 소유). */
public record MessageId(UUID value) {

    public MessageId {
        Objects.requireNonNull(value, "value must not be null");
    }

    @Override
    public String toString() {
        return value.toString();
    }
}
