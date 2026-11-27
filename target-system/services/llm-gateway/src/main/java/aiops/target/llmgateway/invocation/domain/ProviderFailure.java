package aiops.target.llmgateway.invocation.domain;

/** 제공자 호출 실패 종류. 시스템 장애 응답 코드 선택 근거. */
public enum ProviderFailure {
    /** read timeout 경과 또는 제공자의 timeout 응답(504). 504 UPSTREAM_TIMEOUT. */
    TIMED_OUT,
    /** 연결 실패(연결 거부, connect timeout) 또는 제공자의 503 응답. 503 UPSTREAM_UNAVAILABLE. */
    UNAVAILABLE,
    /** 그 밖의 제공자 오류 응답 또는 해석 불가 응답. 502 UPSTREAM_UNAVAILABLE. */
    ERROR_RESPONSE
}
