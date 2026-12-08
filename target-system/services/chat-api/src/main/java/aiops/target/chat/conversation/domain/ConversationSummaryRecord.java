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
        ConversationId conversationId,
        String content,
        MessageId throughMessageId,
        Instant updatedAt,
        String generator,
        int promptVersion) {

    public ConversationSummaryRecord {
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(content, "content must not be null");
        Objects.requireNonNull(throughMessageId, "throughMessageId must not be null");
        Objects.requireNonNull(updatedAt, "updatedAt must not be null");
        Objects.requireNonNull(generator, "generator must not be null");
        if (promptVersion < 1) {
            throw new IllegalArgumentException("promptVersion must be positive");
        }
    }

    /** 기존 저장 형식 호환: 추출 요약 1버전. */
    public ConversationSummaryRecord(
            ConversationId conversationId, String content, MessageId throughMessageId, Instant updatedAt) {
        this(conversationId, content, throughMessageId, updatedAt, SummaryGeneration.EXTRACTIVE, 1);
    }
}
