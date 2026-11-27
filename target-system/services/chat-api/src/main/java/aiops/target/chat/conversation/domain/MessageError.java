package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** 실패한 메시지의 최종 오류 (계약 {@code ErrorDetail}). message는 증상만 기재, 하위 서비스 이름·원인 추측 금지. */
public record MessageError(MessageErrorCode code, String message) {

    public MessageError {
        Objects.requireNonNull(code, "code must not be null");
        Objects.requireNonNull(message, "message must not be null");
        if (message.isBlank()) {
            throw new IllegalArgumentException("message must not be blank");
        }
    }
}
