package aiops.target.chat.conversation.domain;

import java.io.Serial;

/** 해석 불가 {@code page_token}. 정책 거절(INVALID_REQUEST). */
public final class InvalidPageTokenException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    public InvalidPageTokenException() {
        super("page token is not valid");
    }
}
