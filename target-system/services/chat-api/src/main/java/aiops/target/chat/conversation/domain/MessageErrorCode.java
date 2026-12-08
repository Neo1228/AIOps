package aiops.target.chat.conversation.domain;

/**
 * 실패한 어시스턴트 메시지의 오류 코드. contracts/http/common.yaml {@code ErrorCode} enum의 부분 집합 (ContractConformanceTests 검사).
 *
 * <p>정책 거절 전달: {@code AGENT_NOT_FOUND}, {@code WORKSPACE_NOT_FOUND}, {@code QUOTA_EXCEEDED}. 하위 시스템 장애 변환: {@code UPSTREAM_TIMEOUT},
 * {@code UPSTREAM_UNAVAILABLE}. 그 밖의 처리 오류: {@code INTERNAL_ERROR}.
 *
 * <p>대표 HTTP 상태: 정책 거절·내부 오류 응답과, HTTP 상태가 저장되지 않은 이전 행의 대체 값.
 */
public enum MessageErrorCode {
    AGENT_NOT_FOUND(404),
    WORKSPACE_NOT_FOUND(404),
    QUOTA_EXCEEDED(429),
    UPSTREAM_TIMEOUT(504),
    UPSTREAM_UNAVAILABLE(502),
    AGENT_RUN_INCOMPLETE(500),
    INTERNAL_ERROR(500);

    private final int representativeHttpStatus;

    MessageErrorCode(int representativeHttpStatus) {
        this.representativeHttpStatus = representativeHttpStatus;
    }

    public int representativeHttpStatus() {
        return representativeHttpStatus;
    }
}
