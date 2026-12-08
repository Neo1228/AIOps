package aiops.target.chat.conversation.domain;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Base64;
import java.util.Objects;

/**
 * 대화 목록 커서: (created_at, conversation_id). 생성 시각 내림차순의 안정적인 다음 페이지 기준.
 */
public record ConversationPageToken(Instant createdAt, ConversationId conversationId) {

    public ConversationPageToken {
        Objects.requireNonNull(createdAt, "createdAt must not be null");
        Objects.requireNonNull(conversationId, "conversationId must not be null");
    }

    public String encode() {
        String raw = createdAt + "|" + conversationId.value();
        return Base64.getUrlEncoder().withoutPadding().encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    public static ConversationPageToken decode(String token) {
        try {
            String raw = new String(Base64.getUrlDecoder().decode(token), StandardCharsets.UTF_8);
            String[] parts = raw.split("\\|", 2);
            if (parts.length != 2) {
                throw new IllegalArgumentException("invalid token");
            }
            return new ConversationPageToken(
                    Instant.parse(parts[0]), new ConversationId(java.util.UUID.fromString(parts[1])));
        } catch (RuntimeException e) {
            throw new InvalidPageTokenException();
        }
    }
}
