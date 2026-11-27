package aiops.target.chat.conversation.domain;

/** 하위 시스템 장애 종류. 엣지 응답: TIMED_OUT 504 UPSTREAM_TIMEOUT, UNAVAILABLE 503·ERROR_RESPONSE 502 UPSTREAM_UNAVAILABLE. */
public enum DownstreamFailure {
    /** 응답 시간 초과 또는 하위의 504 응답. */
    TIMED_OUT,
    /** 연결 실패 또는 하위의 503 응답. */
    UNAVAILABLE,
    /** 그 밖의 오류 응답, 해석 불가 응답. */
    ERROR_RESPONSE;

    public MessageErrorCode errorCode() {
        return this == TIMED_OUT ? MessageErrorCode.UPSTREAM_TIMEOUT : MessageErrorCode.UPSTREAM_UNAVAILABLE;
    }
}
