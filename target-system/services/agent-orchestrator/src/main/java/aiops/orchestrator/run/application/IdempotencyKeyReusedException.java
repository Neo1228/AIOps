package aiops.orchestrator.run.application;

import aiops.orchestrator.run.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키, 다른 요청 본문. 정책 거절(IDEMPOTENCY_KEY_REUSED). */
public final class IdempotencyKeyReusedException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    public IdempotencyKeyReusedException(IdempotencyKey idempotencyKey) {
        super("idempotency key " + idempotencyKey + " already used with a different request");
    }
}
