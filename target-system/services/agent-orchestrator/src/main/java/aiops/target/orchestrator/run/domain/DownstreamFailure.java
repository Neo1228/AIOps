package aiops.target.orchestrator.run.domain;

/** 하위 호출 시스템 장애 종류. */
public enum DownstreamFailure {
    /** 응답 시간 초과 (호출 측 read timeout·Run 마감, 하위 서비스의 504). 요청 처리 여부 불명. */
    TIMED_OUT,
    /** 연결 실패 (연결 거부·연결 timeout). 요청 미전달. */
    CONNECTION_FAILED,
    /** 요청 전송 뒤 응답 없이 연결 종료. 요청 처리 여부 불명. */
    NO_RESPONSE,
    /** 하위 서비스 오류 응답(5xx, 예상 밖 4xx) 또는 해석 불가 응답 본문. */
    ERROR_RESPONSE;

    /** 하위 서비스의 요청 처리 여부 불명 (모델 호출이면 OUTCOME_UNKNOWN). */
    public boolean isOutcomeUnknown() {
        return this == TIMED_OUT || this == NO_RESPONSE;
    }
}
