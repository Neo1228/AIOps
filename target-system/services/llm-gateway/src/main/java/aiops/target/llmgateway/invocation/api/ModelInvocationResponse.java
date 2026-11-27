package aiops.target.llmgateway.invocation.api;

import aiops.target.llmgateway.invocation.domain.FinishReason;
import aiops.target.llmgateway.invocation.domain.InvocationStatus;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.llmgateway.invocation.domain.ToolCall;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** 계약 {@code ModelInvocation}. {@code model}은 요청 모델 별칭 (실제 업스트림 모델 이름은 이벤트 {@code response_model}). */
public record ModelInvocationResponse(
        @JsonProperty("invocation_id") UUID invocationId,
        @JsonProperty("run_id") UUID runId,
        @JsonProperty("model") String model,
        @JsonProperty("status") InvocationStatus status,
        @JsonProperty("finish_reason") FinishReason finishReason,
        @JsonProperty("output") Output output,
        @JsonProperty("usage") Usage usage,
        @JsonProperty("started_at") Instant startedAt,
        @JsonProperty("completed_at") Instant completedAt) {

    /** 계약 {@code ModelOutput}. content는 finish_reason=TOOL_CALLS이면 null (필드 유지). */
    public record Output(
            @JsonProperty("content") @JsonInclude(JsonInclude.Include.ALWAYS)
            String content,

            @JsonProperty("tool_calls") List<ToolCallBody> toolCalls) {}

    /** 계약 {@code ToolCall}. */
    public record ToolCallBody(
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("arguments") Map<String, Object> arguments) {

        static ToolCallBody from(ToolCall toolCall) {
            return new ToolCallBody(toolCall.toolCallId(), toolCall.toolName(), toolCall.arguments());
        }
    }

    /** 계약 {@code TokenUsage}. */
    public record Usage(
            @JsonProperty("input_tokens") long inputTokens,
            @JsonProperty("output_tokens") long outputTokens) {}

    static ModelInvocationResponse from(ModelInvocation invocation) {
        var completion = invocation.completion();
        return new ModelInvocationResponse(
                invocation.id().value(),
                invocation.runId().value(),
                invocation.requestModel().value(),
                invocation.status(),
                completion.finishReason(),
                new Output(
                        completion.content(),
                        completion.toolCalls().stream().map(ToolCallBody::from).toList()),
                new Usage(completion.usage().inputTokens(), completion.usage().outputTokens()),
                invocation.startedAt(),
                invocation.completedAt());
    }
}
