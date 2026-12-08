package aiops.target.chat.conversation.domain;

import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Objects;

/**
 * 대화 첨부 문서. 텍스트만 저장하며 내용은 Agent Run 맥락에 포함된다.
 *
 * @param filename 표시 이름 (경로 아님)
 * @param mediaType {@code text/plain}, {@code text/markdown}만 허용
 * @param content 1~{@value #MAX_CONTENT_CHARS}자
 */
public record ConversationAttachment(
        AttachmentId id,
        ConversationId conversationId,
        String filename,
        String mediaType,
        String content,
        Instant createdAt) {

    public static final int MAX_PER_CONVERSATION = 2;
    public static final int MAX_CONTENT_CHARS = 4_000;
    public static final int MAX_FILENAME_CHARS = 128;
    public static final int MAX_CONTEXT_CHARS = 8_000;

    public ConversationAttachment {
        Objects.requireNonNull(id, "id must not be null");
        Objects.requireNonNull(conversationId, "conversationId must not be null");
        Objects.requireNonNull(createdAt, "createdAt must not be null");
        filename = normalizedFilename(filename);
        mediaType = normalizedMediaType(mediaType);
        if (content == null || content.isBlank()) {
            throw new InvalidAttachmentException("attachment content is empty");
        }
        if (content.length() > MAX_CONTENT_CHARS) {
            throw new InvalidAttachmentException("attachment content exceeds " + MAX_CONTENT_CHARS + " chars");
        }
    }

    /** Agent Run 맥락용 텍스트. 항목 구분과 8,000자 상한을 적용한다. */
    public static String contextText(List<ConversationAttachment> attachments) {
        if (attachments.isEmpty()) {
            return "";
        }
        StringBuilder text = new StringBuilder();
        for (ConversationAttachment attachment : attachments) {
            if (!text.isEmpty()) {
                text.append("\n\n");
            }
            text.append("Attached file: ").append(attachment.filename()).append('\n');
            text.append(attachment.content());
        }
        if (text.length() > MAX_CONTEXT_CHARS) {
            return text.substring(0, MAX_CONTEXT_CHARS - 14) + "\n[truncated]";
        }
        return text.toString();
    }

    private static String normalizedFilename(String filename) {
        if (filename == null || filename.isBlank()) {
            throw new InvalidAttachmentException("attachment filename is empty");
        }
        String trimmed = filename.trim();
        if (trimmed.length() > MAX_FILENAME_CHARS) {
            throw new InvalidAttachmentException("attachment filename exceeds " + MAX_FILENAME_CHARS + " chars");
        }
        return trimmed;
    }

    private static String normalizedMediaType(String mediaType) {
        String value = mediaType == null || mediaType.isBlank() ? "text/plain" : mediaType.toLowerCase(Locale.ROOT);
        if (!value.equals("text/plain") && !value.equals("text/markdown")) {
            throw new InvalidAttachmentException("attachment media type must be text/plain or text/markdown");
        }
        return value;
    }
}
