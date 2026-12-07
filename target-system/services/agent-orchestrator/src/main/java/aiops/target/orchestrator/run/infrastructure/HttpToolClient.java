package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.shared.web.HeaderNames;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.function.Supplier;

/** tool-runtime HTTP 클라이언트 (계약 contracts/http/tool-runtime.openapi.yaml). */
public final class HttpToolClient implements ToolClient {

    private final DownstreamHttpClient http;

    public HttpToolClient(URI baseUrl, Duration connectTimeout, Duration readTimeout) {
        this(baseUrl, connectTimeout, () -> readTimeout);
    }

    public HttpToolClient(URI baseUrl, Duration connectTimeout, Supplier<Duration> readTimeout) {
        this.http = new DownstreamHttpClient(Downstream.TOOL_RUNTIME, baseUrl, connectTimeout, readTimeout);
    }

    /** 적용 중인 read timeout. */
    public Duration readTimeout() {
        return http.readTimeout();
    }

    @Override
    public List<ToolDefinition> listTools(PropagationContext context, Duration timeout) {
        ToolListResponse response = http.get("/v1/tools", context, timeout, ToolListResponse.class);
        if (response.items() == null) {
            throw invalid("upstream response misses items");
        }
        return response.items().stream().map(HttpToolClient::toDefinition).toList();
    }

    @Override
    public ToolResult executeTool(
            WorkspaceId workspaceId,
            AgentRunId runId,
            ToolCall toolCall,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout) {
        ToolExecutionResponse response = http.post(
                "/v1/tool-executions",
                new ExecuteToolBody(
                        workspaceId.value(),
                        runId.value(),
                        toolCall.toolCallId(),
                        toolCall.toolName(),
                        toolCall.arguments()),
                Map.of(HeaderNames.IDEMPOTENCY_KEY, idempotencyKey),
                context,
                timeout,
                ToolExecutionResponse.class);
        if (response.invocationId() == null || response.output() == null) {
            throw invalid("upstream response misses invocation_id or output");
        }
        return new ToolResult(response.invocationId(), http.jsonMapper().writeValueAsString(response.output()));
    }

    private static ToolDefinition toDefinition(ToolDefinitionBody body) {
        if (body == null || body.toolName() == null || body.inputSchema() == null) {
            throw invalid("upstream tool definition misses tool_name or input_schema");
        }
        return new ToolDefinition(body.toolName(), body.description(), body.inputSchema());
    }

    private static DownstreamFailedException invalid(String symptom) {
        return new DownstreamFailedException(Downstream.TOOL_RUNTIME, DownstreamFailure.ERROR_RESPONSE, symptom);
    }

    record ExecuteToolBody(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("arguments") Map<String, Object> arguments) {}

    record ToolExecutionResponse(
            @JsonProperty("invocation_id") UUID invocationId,
            @JsonProperty("output") Map<String, Object> output) {}

    record ToolListResponse(@JsonProperty("items") List<ToolDefinitionBody> items) {}

    record ToolDefinitionBody(
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("description") String description,
            @JsonProperty("input_schema") Map<String, Object> inputSchema) {}
}
