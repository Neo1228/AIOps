package aiops.target.shared.web;

/** 같은 멱등 키, 다른 요청 본문. 정책 거절(IDEMPOTENCY_KEY_REUSED). */
public class IdempotencyKeyReusedException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public IdempotencyKeyReusedException(Object idempotencyKey) {
        super("idempotency key already used with a different request: " + idempotencyKey);
    }
}
