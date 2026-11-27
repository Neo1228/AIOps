package aiops.target.shared.web;

/**
 * 공용 오류 코드 문자열 (contracts/http/common.yaml {@code ErrorCode}). 서비스 {@code ErrorCode} enum은 이 중 자기 응답에 쓰는 부분 집합을
 * 정의하고 ContractConformanceTests가 검사한다.
 */
public final class ErrorCodes {

    public static final String INVALID_REQUEST = "INVALID_REQUEST";
    public static final String INTERNAL_ERROR = "INTERNAL_ERROR";
    public static final String IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED";
    public static final String IDEMPOTENCY_REQUEST_IN_PROGRESS = "IDEMPOTENCY_REQUEST_IN_PROGRESS";

    private ErrorCodes() {}
}
