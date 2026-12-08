package aiops.target.toolruntime.execution.api;

import aiops.target.toolruntime.execution.domain.BatchToolExecutionOutcome;
import aiops.target.toolruntime.execution.domain.BatchToolExecutionStatus;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** 계약 {@code BatchToolExecutionResponse}. 요청 순서 보존. */
public record BatchToolExecutionResponse(
        @JsonProperty("items") List<Outcome> items) {

    /** 실행 완료는 execution, 거절·실패는 error를 포함한다. */
    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record Outcome(
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("status") BatchToolExecutionStatus status,
            @JsonProperty("execution") ToolExecutionResponse execution,
            @JsonProperty("error") Error error) {}

    public record Error(
            @JsonProperty("code") String code,
            @JsonProperty("detail") String detail) {}

    static BatchToolExecutionResponse from(List<BatchToolExecutionOutcome> items) {
        return new BatchToolExecutionResponse(items.stream()
                .map(item -> new Outcome(
                        item.toolCallId(),
                        item.toolName().value(),
                        item.status(),
                        item.execution() == null ? null : ToolExecutionResponse.from(item.execution()),
                        item.errorCode() == null ? null : new Error(item.errorCode(), item.detail())))
                .toList());
    }
}
