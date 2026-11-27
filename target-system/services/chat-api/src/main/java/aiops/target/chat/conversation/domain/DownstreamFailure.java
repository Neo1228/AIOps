package aiops.target.chat.conversation.domain;

/** 하위 시스템 장애 종류. 엣지 응답: TIMED_OUT 504 UPSTREAM_TIMEOUT, UNAVAILABLE 503·ERROR_RESPONSE 502 UPSTREAM_UNAVAILABLE. */
public enum DownstreamFailure {
    /** 응답 시간 초과 또는 하위의 504 응답. */
    TIMED_OUT(504),
    /** 연결 실패 또는 하위의 503 응답. */
    UNAVAILABLE(503),
    /** 그 밖의 오류 응답, 해석 불가 응답. */
    ERROR_RESPONSE(502);

    private final int httpStatus;

    DownstreamFailure(int httpStatus) {
        this.httpStatus = httpStatus;
    }

    public MessageErrorCode errorCode() {
        return this == TIMED_OUT ? MessageErrorCode.UPSTREAM_TIMEOUT : MessageErrorCode.UPSTREAM_UNAVAILABLE;
    }

    /** 엣지 응답 HTTP 상태. */
    public int httpStatus() {
        return httpStatus;
    }

    /** 어시스턴트 메시지 기록 상태: 시간 초과는 결과 미확인(OUTCOME_UNKNOWN), 그 밖은 FAILED. */
    public MessageStatus messageStatus() {
        return this == TIMED_OUT ? MessageStatus.OUTCOME_UNKNOWN : MessageStatus.FAILED;
    }
}
