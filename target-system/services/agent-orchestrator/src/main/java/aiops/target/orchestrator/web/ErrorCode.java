package aiops.target.orchestrator.web;

/**
 * agent-orchestrator 응답·Run 기록 오류 코드. contracts/http/common.yaml {@code ErrorCode} enum의 부분 집합 (ContractConformanceTests
 * 검사).
 *
 * <p>한 번 정한 코드 변경 금지, 추가만 허용.
 */
public enum ErrorCode {
    INVALID_REQUEST,
    AGENT_NOT_FOUND,
    AGENT_RUN_NOT_FOUND,
    WORKSPACE_NOT_FOUND,
    TOOL_NOT_FOUND,
    IDEMPOTENCY_REQUEST_IN_PROGRESS,
    ILLEGAL_STATUS_TRANSITION,
    IDEMPOTENCY_KEY_REUSED,
    QUOTA_EXCEEDED,
    INTERNAL_ERROR,
    UPSTREAM_UNAVAILABLE,
    UPSTREAM_TIMEOUT,
    OUTCOME_UNRESOLVED
}
