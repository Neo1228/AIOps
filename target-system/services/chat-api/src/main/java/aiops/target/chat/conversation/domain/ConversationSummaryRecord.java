package aiops.target.chat.conversation.domain;

import java.time.Instant;
import java.util.Objects;

/**
 * 대화별 저장 요약. {@code throughMessageId}까지의 메시지가 요약에 포함됐다는 표식이다.
 *
 * @param content 요약 본문 (헤더 포함)
 * @param throughMessageId 마지막으로 요약에 포함한 메시지
 */
public record ConversationSummaryRecord(
        ConversationId conversationId, String content, MessageId throughMessageId, Instant updatedAt) {

    public ConversationSummaryRecord {
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(content, "content must not be null");
        Objects.requireNonNull(throughMessageId, "throughMessageId must not be null");
        Objects.requireNonNull(updatedAt, "updatedAt must not be null");
    }
}
