package aiops.target.toolruntime.execution.domain;

/** 툴 내부 오류(입력 오류 제외). 실행 기록 상태 FAILED. HTTP {@code 502 TOOL_EXECUTION_FAILED}. */
public class ToolExecutionFailedException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final transient ToolExecution execution;

    public ToolExecutionFailedException(ToolExecution execution, Throwable cause) {
        super("tool execution failed: " + execution.toolName(), cause);
        this.execution = execution;
    }

    public ToolExecution execution() {
        return execution;
    }
}
