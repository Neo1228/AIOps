package aiops.target.toolruntime.execution.domain;

/** 일괄 실행 항목 상태. REJECTED는 실행 전 거절(정책·입력·멱등), 나머지는 실행 결과. */
public enum BatchToolExecutionStatus {
    COMPLETED,
    REJECTED,
    FAILED,
    TIMED_OUT
}
