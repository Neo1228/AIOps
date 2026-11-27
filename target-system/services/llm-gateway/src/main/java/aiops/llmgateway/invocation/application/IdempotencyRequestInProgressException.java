package aiops.llmgateway.invocation.application;

import aiops.llmgateway.invocation.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키의 첫 요청 처리 중. 정책 거절(IDEMPOTENCY_REQUEST_IN_PROGRESS). */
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
