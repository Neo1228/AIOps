package aiops.target.chat.conversation.domain;

/** 하위 정책 거절 종류. 엣지 응답에 같은 코드·상태 그대로 전달. */
public enum AgentRunRejection {
    /** 404: 에이전트 정의 부재. */
    AGENT_NOT_FOUND,
    /** 404: 워크스페이스 부재 (Run REJECTED). */
    WORKSPACE_NOT_FOUND,
    /** 429: 워크스페이스 토큰 쿼터 부족 (Run REJECTED). */
    QUOTA_EXCEEDED;

    public MessageErrorCode errorCode() {
        return switch (this) {
            case AGENT_NOT_FOUND -> MessageErrorCode.AGENT_NOT_FOUND;
            case WORKSPACE_NOT_FOUND -> MessageErrorCode.WORKSPACE_NOT_FOUND;
            case QUOTA_EXCEEDED -> MessageErrorCode.QUOTA_EXCEEDED;
        };
    }
}
