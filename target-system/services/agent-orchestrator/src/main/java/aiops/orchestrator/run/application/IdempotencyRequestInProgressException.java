package aiops.orchestrator.run.application;

import aiops.orchestrator.run.domain.IdempotencyKey;
import java.io.Serial;

/** 같은 멱등 키의 첫 요청 실행 중 (Run 미종료). 정책 거절(IDEMPOTENCY_REQUEST_IN_PROGRESS). */
public final class IdempotencyRequestInProgressException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    public IdempotencyRequestInProgressException(IdempotencyKey idempotencyKey) {
        super("request with idempotency key " + idempotencyKey + " is in progress");
    }
}
