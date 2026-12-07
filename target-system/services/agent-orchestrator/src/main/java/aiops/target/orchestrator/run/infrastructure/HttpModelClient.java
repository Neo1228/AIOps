package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelFinishReason;
import aiops.target.orchestrator.run.domain.ModelMessage;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.ModelTool;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.shared.web.HeaderNames;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Supplier;

/** llm-gateway 모델 호출 HTTP 클라이언트 (계약 contracts/http/llm-gateway.openapi.yaml). 재시도 없음. */
public final class HttpModelClient implements ModelClient {

    private final DownstreamHttpClient http;

    public HttpModelClient(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this(baseUrl, connectTimeout, () -> readTimeout);
    }

    public HttpModelClient(URI baseUrl, Duration connectTimeout, Supplier<Duration> readTimeout) {
        this.http = new DownstreamHttpClient(Downstream.LLM_GATEWAY, baseUrl, connectTimeout, readTimeout);
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return http.readTimeout();
    }

    @Override
    public ModelCompletion invokeModel(
            ModelPrompt prompt, String idempotencyKey, PropagationContext context, Duration timeout) {
        InvocationResponse response = http.post(
                "/v1/model-invocations",
                toBody(prompt),
                Map.of(HeaderNames.IDEMPOTENCY_KEY, idempotencyKey),
                context,
                timeout,
                InvocationResponse.class);
        return toCompletion(response);
    }

    private static InvokeModelBody toBody(ModelPrompt prompt) {
        List<MessageBody> messages =
                prompt.messages().stream().map(HttpModelClient::toMessage).toList();
        List<ToolBody> tools = prompt.tools().isEmpty()
                ? null
                : prompt.tools().stream().map(HttpModelClient::toTool).toList();
        return new InvokeModelBody(
                prompt.workspaceId().value(),
                prompt.runId().value(),
                prompt.reservationId().value(),
                prompt.model(),
                messages,
                tools,
                prompt.maxOutputTokens());
    }

    private static MessageBody toMessage(ModelMessage message) {
        List<ToolCallBody> toolCalls = message.toolCalls().isEmpty()
                ? null
                : message.toolCalls().stream()
                        .map(call -> new ToolCallBody(call.toolCallId(), call.toolName(), call.arguments()))
                        .toList();
        return new MessageBody(message.role().name(), message.content(), message.toolCallId(), toolCalls);
    }

    private static ToolBody toTool(ModelTool tool) {
        return new ToolBody(tool.toolName(), tool.description(), tool.inputSchema());
    }

    private static ModelCompletion toCompletion(InvocationResponse response) {
        if (response.invocationId() == null
                || response.model() == null
                || response.finishReason() == null
                || response.output() == null
                || response.usage() == null
                || response.usage().inputTokens() == null
                || response.usage().outputTokens() == null) {
            throw invalid("upstream response misses invocation_id, model, finish_reason, output or usage");
        }
        List<ToolCall> toolCalls = response.output().toolCalls() == null
                ? List.of()
                : response.output().toolCalls().stream()
                        .map(HttpModelClient::toToolCall)
                        .toList();
        String content = response.output().content();
        if (toolCalls.isEmpty() && content == null) {
            throw invalid("upstream response misses both content and tool_calls");
        }
        ModelFinishReason finishReason = finishReasonOf(response.finishReason());
        if ((finishReason == ModelFinishReason.TOOL_CALLS) == toolCalls.isEmpty()) {
            throw invalid("upstream response finish_reason does not match tool_calls");
        }
        try {
            TokenUsage usage = new TokenUsage(
                    response.usage().inputTokens(), response.usage().outputTokens());
            return new ModelCompletion(
                    response.invocationId(), response.model(), finishReason, content, toolCalls, usage);
        } catch (IllegalArgumentException e) {
            throw invalid("upstream response has negative token usage");
        }
    }

    /** 계약 밖 값(새 enum 값 포함)은 해석 불가 응답. */
    private static ModelFinishReason finishReasonOf(String value) {
        try {
            return ModelFinishReason.valueOf(value);
        } catch (IllegalArgumentException e) {
            throw invalid("upstream response has unknown finish_reason");
        }
    }

    private static ToolCall toToolCall(ToolCallBody body) {
        if (body == null || body.toolCallId() == null || body.toolName() == null) {
            throw invalid("upstream tool call misses tool_call_id or tool_name");
        }
        return new ToolCall(body.toolCallId(), body.toolName(), body.arguments() == null ? Map.of() : body.arguments());
    }

    private static DownstreamFailedException invalid(String symptom) {
        return new DownstreamFailedException(Downstream.LLM_GATEWAY, DownstreamFailure.ERROR_RESPONSE, symptom);
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record InvokeModelBody(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("reservation_id") UUID reservationId,
            @JsonProperty("model") String model,
            @JsonProperty("messages") List<MessageBody> messages,
            @JsonProperty("tools") List<ToolBody> tools,
            @JsonProperty("max_output_tokens") int maxOutputTokens) {}

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record MessageBody(
            @JsonProperty("role") String role,
            @JsonProperty("content") String content,
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_calls") List<ToolCallBody> toolCalls) {}

    @JsonInclude(JsonInclude.Include.NON_NULL)
    record ToolBody(
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("description") String description,
            @JsonProperty("input_schema") Map<String, Object> inputSchema) {}

    record ToolCallBody(
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("arguments") Map<String, Object> arguments) {}

    record InvocationResponse(
            @JsonProperty("invocation_id") UUID invocationId,
            @JsonProperty("model") String model,
            @JsonProperty("finish_reason") String finishReason,
            @JsonProperty("output") OutputBody output,
            @JsonProperty("usage") UsageBody usage) {}

    record OutputBody(
            @JsonProperty("content") String content,
            @JsonProperty("tool_calls") List<ToolCallBody> toolCalls) {}

    record UsageBody(
            @JsonProperty("input_tokens") Long inputTokens,
            @JsonProperty("output_tokens") Long outputTokens) {}
}
