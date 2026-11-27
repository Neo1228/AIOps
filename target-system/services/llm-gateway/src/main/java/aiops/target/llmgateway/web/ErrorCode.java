package aiops.target.llmgateway.web;

/**
 * llm-gateway 응답 오류 코드. contracts/http/common.yaml {@code ErrorCode} enum의 부분 집합 (ContractConformanceTests 검사).
 *
 * <p>한 번 정한 코드 변경 금지, 추가만 허용.
 */
public enum ErrorCode {
    INVALID_REQUEST,
    MODEL_NOT_FOUND,
    IDEMPOTENCY_REQUEST_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    INTERNAL_ERROR,
    UPSTREAM_UNAVAILABLE,
    UPSTREAM_TIMEOUT
}
