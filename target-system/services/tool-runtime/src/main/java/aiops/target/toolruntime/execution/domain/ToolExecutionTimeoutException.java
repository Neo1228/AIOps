package aiops.target.toolruntime.execution.domain;

/** 툴 실행 timeout. 실행 기록 상태 TIMED_OUT. HTTP {@code 504 TOOL_EXECUTION_TIMEOUT}. */
public class ToolExecutionTimeoutException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final transient ToolExecution execution;

    public ToolExecutionTimeoutException(ToolExecution execution) {
        super("tool execution timed out: " + execution.toolName());
        this.execution = execution;
    }

    public ToolExecution execution() {
        return execution;
    }
}
