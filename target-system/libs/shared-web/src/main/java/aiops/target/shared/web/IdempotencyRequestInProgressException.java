package aiops.target.shared.web;

/** 같은 멱등 키의 첫 요청 처리 중. 정책 거절(IDEMPOTENCY_REQUEST_IN_PROGRESS). */
public class IdempotencyRequestInProgressException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public IdempotencyRequestInProgressException(Object idempotencyKey) {
        super("request with the same idempotency key is in progress: " + idempotencyKey);
    }

    public IdempotencyRequestInProgressException(Object idempotencyKey, int attempts) {
        super("request with the same idempotency key not resolved after " + attempts + " attempts: " + idempotencyKey);
    }
}
