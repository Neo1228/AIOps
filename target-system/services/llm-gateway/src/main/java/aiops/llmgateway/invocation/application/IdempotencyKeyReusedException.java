package aiops.llmgateway.invocation.application;

import aiops.llmgateway.invocation.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키, 다른 요청 본문. 정책 거절(IDEMPOTENCY_KEY_REUSED). */
public final class IdempotencyKeyReusedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient IdempotencyKey idempotencyKey;

    public IdempotencyKeyReusedException(IdempotencyKey idempotencyKey) {
        super("idempotency key reused with a different request");
        this.idempotencyKey = idempotencyKey;
    }

    public IdempotencyKey idempotencyKey() {
        return idempotencyKey;
    }
}
