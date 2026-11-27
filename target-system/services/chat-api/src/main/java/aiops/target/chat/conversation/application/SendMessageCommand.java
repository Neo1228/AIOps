package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.ConversationId;
import aiops.target.chat.conversation.domain.IdempotencyKey;
import aiops.target.chat.conversation.domain.MessageContent;
import java.util.Objects;

/** 메시지 전송 요청. 멱등 판정 대상 본문: content (키 범위는 대화 단위). */
public record SendMessageCommand(ConversationId conversationId, MessageContent content, IdempotencyKey idempotencyKey) {

    public SendMessageCommand {
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(content, "content must not be null");
        Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
    }
}
