package aiops.target.chat.conversation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import java.util.Objects;

/**
 * 메시지 전송 1건: 멱등 키, 사용자 메시지와 그 응답 어시스턴트 메시지의 쌍. 멱등 재요청 판정 단위.
 *
 * @param idempotencyKey 대화 안에서 유일한 전송 멱등 키
 * @param userMessage 사용자 메시지 (ACCEPTED)
 * @param assistantMessage 응답 어시스턴트 메시지
 */
public record MessageExchange(IdempotencyKey idempotencyKey, Message userMessage, Message assistantMessage) {

    public MessageExchange {
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        Objects.requireNonNull(userMessage, "userMessage must not be null");
        Objects.requireNonNull(assistantMessage, "assistantMessage must not be null");
        if (userMessage.role() != MessageRole.USER || assistantMessage.role() != MessageRole.ASSISTANT) {
            throw new IllegalArgumentException("exchange requires a user message and an assistant message");
        }
        if (!userMessage.conversationId().equals(assistantMessage.conversationId())) {
            throw new IllegalArgumentException("exchange messages must belong to the same conversation");
        }
    }

    /** 멱등 재요청 판정: 같은 사용자 메시지 내용 여부. */
    public boolean matchesRequest(MessageContent content) {
        return userMessage.content().map(content.value()::equals).orElse(false);
    }
}
