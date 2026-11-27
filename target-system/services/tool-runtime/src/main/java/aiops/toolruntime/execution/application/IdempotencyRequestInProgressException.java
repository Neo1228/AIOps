package aiops.toolruntime.execution.application;

import aiops.toolruntime.execution.domain.IdempotencyKey;

/** 같은 멱등 키의 첫 요청 처리 중. HTTP {@code 409 IDEMPOTENCY_REQUEST_IN_PROGRESS}. */
public class IdempotencyRequestInProgressException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public IdempotencyRequestInProgressException(IdempotencyKey key) {
        super("request with the same idempotency key is in progress: " + key);
    }
}
