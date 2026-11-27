package aiops.target.orchestrator.run.domain;

import java.util.Objects;

/** Run 입력 대화 맥락의 메시지 하나. */
public record InputMessage(MessageRole role, String content) {

    public InputMessage {
        Objects.requireNonNull(role, "role must not be null");
        Objects.requireNonNull(content, "content must not be null");
        if (content.isEmpty()) {
            throw new IllegalArgumentException("content must not be empty");
        }
    }
}
