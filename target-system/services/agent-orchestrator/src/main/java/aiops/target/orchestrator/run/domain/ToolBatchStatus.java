package aiops.target.orchestrator.run.domain;

/** 일괄 툴 실행 항목 상태. */
public enum ToolBatchStatus {
    COMPLETED,
    REJECTED,
    FAILED,
    TIMED_OUT
}
