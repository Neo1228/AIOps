package aiops.chat.conversation.application;

import aiops.chat.conversation.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키의 첫 요청 처리 중 (어시스턴트 메시지 IN_PROGRESS). 정책 거절(IDEMPOTENCY_REQUEST_IN_PROGRESS). */
public final class IdempotencyRequestInProgressException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient IdempotencyKey idempotencyKey;

    public IdempotencyRequestInProgressException(IdempotencyKey idempotencyKey) {
        super("request with the same idempotency key is in progress");
        this.idempotencyKey = idempotencyKey;
    }

    public IdempotencyKey idempotencyKey() {
        return idempotencyKey;
    }
}
