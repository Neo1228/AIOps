package aiops.target.chat.conversation.application;

import aiops.target.chat.conversation.domain.MessageError;
import java.io.Serial;
import java.util.Objects;

/** 멱등 재요청 대상 전송의 기존 실패 결과 (어시스턴트 메시지 FAILED·OUTCOME_UNKNOWN). 기록된 오류 코드·HTTP 상태 그대로 응답. */
public final class MessageExchangeFailedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient MessageError error;

    public MessageExchangeFailedException(MessageError error) {
        super(Objects.requireNonNull(error, "error must not be null").message());
        this.error = error;
    }

    public MessageError error() {
        return error;
    }
}
