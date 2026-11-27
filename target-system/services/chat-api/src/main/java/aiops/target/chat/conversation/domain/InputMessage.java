package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** Agent Run 입력 맥락의 메시지 하나 (계약 agent-orchestrator {@code InputMessage}). 내용 1~8000자. */
public record InputMessage(MessageRole role, String content) {

    public InputMessage {
        Objects.requireNonNull(role, "role must not be null");
        Objects.requireNonNull(content, "content must not be null");
        if (content.isEmpty() || content.length() > MessageContent.MAX_LENGTH) {
            throw new IllegalArgumentException("content must be 1.." + MessageContent.MAX_LENGTH + " chars");
        }
    }
}
