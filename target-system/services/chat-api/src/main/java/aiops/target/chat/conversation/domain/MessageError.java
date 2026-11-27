package aiops.target.chat.conversation.domain;

import java.util.Objects;

/**
 * 실패·결과 미확인 메시지의 최종 오류 (계약 {@code ErrorDetail}). message는 증상만 기재, 하위 서비스 이름·원인 추측 금지. httpStatus는 최초
 * 응답의 HTTP 상태 (멱등 재전송 시 같은 상태로 응답).
 */
public record MessageError(MessageErrorCode code, String message, int httpStatus) {

    public MessageError {
        Objects.requireNonNull(code, "code must not be null");
        Objects.requireNonNull(message, "message must not be null");
        if (message.isBlank()) {
            throw new IllegalArgumentException("message must not be blank");
        }
        if (httpStatus < 400 || httpStatus > 599) {
            throw new IllegalArgumentException("httpStatus must be between 400 and 599: " + httpStatus);
        }
    }

    /** 오류 코드의 대표 HTTP 상태를 쓰는 오류. */
    public static MessageError of(MessageErrorCode code, String message) {
        Objects.requireNonNull(code, "code must not be null");
        return new MessageError(code, message, code.representativeHttpStatus());
    }
}
