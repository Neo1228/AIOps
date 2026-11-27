package aiops.target.shared.web;

/** 서비스 간 HTTP 호출의 표준 헤더 이름 (design-conventions §6). */
public final class StandardHeaders {

    /** W3C trace context. */
    public static final String TRACEPARENT = "traceparent";

    /** W3C baggage. workspace_id 전파 용도. */
    public static final String BAGGAGE = "baggage";

    /** 생성 요청 멱등성 키. */
    public static final String IDEMPOTENCY_KEY = "Idempotency-Key";

    /** 요청 식별자. 오류 응답의 request_id와 동일 값. */
    public static final String REQUEST_ID = "X-Request-Id";

    private StandardHeaders() {}
}
