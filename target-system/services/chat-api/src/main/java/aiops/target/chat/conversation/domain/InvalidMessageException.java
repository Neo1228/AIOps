package aiops.target.chat.conversation.domain;

import java.io.Serial;

/** 사용자 메시지 입력 오류: 빈 내용, 길이 초과. 정책 거절(INVALID_MESSAGE). 메시지는 증상만 기재. */
public final class InvalidMessageException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    public InvalidMessageException(String symptom) {
        super(symptom);
    }
}
