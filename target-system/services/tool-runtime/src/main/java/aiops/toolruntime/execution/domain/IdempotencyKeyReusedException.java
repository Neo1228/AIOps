package aiops.toolruntime.execution.domain;

/** 같은 멱등 키, 다른 요청 본문. HTTP {@code 422 IDEMPOTENCY_KEY_REUSED}. */
public class IdempotencyKeyReusedException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public IdempotencyKeyReusedException(IdempotencyKey key) {
        super("idempotency key already used with a different request: " + key);
    }
}
