package aiops.target.chat.conversation.domain;

/**
 * 사용자 메시지 내용. 1~{@value #MAX_LENGTH}자, 공백만으로 구성 불가 (계약 {@code SendMessageRequest.content}).
 *
 * <p>위반 시 {@link InvalidMessageException} (정책 거절 INVALID_MESSAGE).
 */
public record MessageContent(String value) {

    public static final int MAX_LENGTH = 8000;

    public MessageContent {
        if (value == null || value.isBlank()) {
            throw new InvalidMessageException("message content is empty");
        }
        if (value.length() > MAX_LENGTH) {
            throw new InvalidMessageException("message content exceeds " + MAX_LENGTH + " chars");
        }
    }
}
