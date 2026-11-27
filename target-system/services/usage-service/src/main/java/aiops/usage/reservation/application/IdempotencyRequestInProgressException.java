package aiops.usage.reservation.application;

import aiops.usage.reservation.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키의 다른 요청이 처리 중이라 재판정 횟수 안에 결과 미확정. 정책 거절(IDEMPOTENCY_REQUEST_IN_PROGRESS). */
public final class IdempotencyRequestInProgressException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient IdempotencyKey idempotencyKey;

    public IdempotencyRequestInProgressException(IdempotencyKey idempotencyKey, int attempts) {
        super("request with the same idempotency key not settled after " + attempts + " attempts");
        this.idempotencyKey = idempotencyKey;
    }

    public IdempotencyKey idempotencyKey() {
        return idempotencyKey;
    }
}
