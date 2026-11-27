package aiops.target.chat.conversation.domain;

/**
 * 실패한 어시스턴트 메시지의 오류 코드. contracts/http/common.yaml {@code ErrorCode} enum의 부분 집합 (ContractConformanceTests 검사).
 *
 * <p>정책 거절 전달: {@code AGENT_NOT_FOUND}, {@code WORKSPACE_NOT_FOUND}, {@code QUOTA_EXCEEDED}. 하위 시스템 장애 변환: {@code UPSTREAM_TIMEOUT},
 * {@code UPSTREAM_UNAVAILABLE}. 그 밖의 처리 오류: {@code INTERNAL_ERROR}.
 */
public enum MessageErrorCode {
    AGENT_NOT_FOUND,
    WORKSPACE_NOT_FOUND,
    QUOTA_EXCEEDED,
    UPSTREAM_TIMEOUT,
    UPSTREAM_UNAVAILABLE,
    INTERNAL_ERROR
}
