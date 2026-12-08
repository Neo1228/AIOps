package aiops.target.chat.web;

/**
 * chat-api 응답 오류 코드. contracts/http/common.yaml {@code ErrorCode} enum의 부분 집합 (ContractConformanceTests 검사).
 *
 * <p>한 번 정한 코드 변경 금지, 추가만 허용.
 */
public enum ErrorCode {
    INVALID_REQUEST,
    INVALID_MESSAGE,
    CONVERSATION_NOT_FOUND,
    ATTACHMENT_NOT_FOUND,
    ATTACHMENT_LIMIT_EXCEEDED,
    INVALID_ATTACHMENT,
    AGENT_NOT_FOUND,
    WORKSPACE_NOT_FOUND,
    IDEMPOTENCY_REQUEST_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    QUOTA_EXCEEDED,
    AGENT_RUN_INCOMPLETE,
    INTERNAL_ERROR,
    UPSTREAM_UNAVAILABLE,
    UPSTREAM_TIMEOUT
}
