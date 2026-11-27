package aiops.target.shared.web;

/** 오류 분류. 정상적인 정책 거절과 시스템 장애의 구분 기준. */
public enum ErrorCategory {
    /** 정상적인 정책 거절 (400, 404, 409, 422, 429). 시스템 장애 아님. */
    POLICY_REJECTION,

    /** 시스템 장애 (500, 502, 503, 504). */
    SYSTEM_FAILURE
}
