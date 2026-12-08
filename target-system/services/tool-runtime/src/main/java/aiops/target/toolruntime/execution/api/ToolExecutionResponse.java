package aiops.target.toolruntime.execution.api;

import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionStatus;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;

/** 계약 {@code ToolExecution}. */
public record ToolExecutionResponse(
        @JsonProperty("invocation_id") UUID invocationId,
        @JsonProperty("run_id") UUID runId,
        @JsonProperty("tool_call_id") String toolCallId,
        @JsonProperty("tool_name") String toolName,
        @JsonProperty("status") ToolExecutionStatus status,
        @JsonProperty("output") Map<String, Object> output,
        @JsonProperty("started_at") Instant startedAt,
        @JsonProperty("completed_at") Instant completedAt) {

    public static ToolExecutionResponse from(ToolExecution execution) {
        return new ToolExecutionResponse(
                execution.invocationId(),
                execution.runId(),
                execution.toolCallId(),
                execution.toolName().value(),
                execution.status(),
                execution.output(),
                execution.startedAt(),
                execution.completedAt());
    }
}
