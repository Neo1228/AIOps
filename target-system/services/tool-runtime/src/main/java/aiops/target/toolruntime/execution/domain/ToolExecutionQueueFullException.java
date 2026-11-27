package aiops.target.toolruntime.execution.domain;

/**
 * 툴 실행 대기열 포화(실행 스레드·대기열 상한 도달)로 실행 미시작. 실행 기록 상태 IN_PROGRESS 그대로 폐기, 멱등 키 해제. HTTP
 * {@code 503 UPSTREAM_UNAVAILABLE}.
 */
public class ToolExecutionQueueFullException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final transient ToolExecution execution;

    public ToolExecutionQueueFullException(ToolExecution execution, Throwable cause) {
        super("tool execution queue is full: " + execution.toolName(), cause);
        this.execution = execution;
    }

    public ToolExecution execution() {
        return execution;
    }
}
