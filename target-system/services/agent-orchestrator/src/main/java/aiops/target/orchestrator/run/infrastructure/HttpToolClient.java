package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ToolBatchResult;
import aiops.target.orchestrator.run.domain.ToolBatchStatus;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import aiops.target.orchestrator.run.domain.ToolInvocation;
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

    @Override
    public List<ToolBatchResult> executeTools(
            WorkspaceId workspaceId,
            AgentRunId runId,
            List<ToolInvocation> invocations,
            PropagationContext context,
            Duration timeout) {
        BatchResponse response = http.post(
                "/v1/tool-executions/batch",
                new ExecuteToolBatchBody(
                        workspaceId.value(),
                        runId.value(),
                        invocations.stream()
                                .map(invocation -> new ExecuteToolBatchCall(
                                        invocation.toolCall().toolCallId(),
                                        invocation.toolCall().toolName(),
                                        invocation.toolCall().arguments(),
                                        invocation.idempotencyKey()))
                                .toList()),
                Map.of(),
                context,
                timeout,
                BatchResponse.class);
        if (response.items() == null || response.items().size() != invocations.size()) {
            throw invalid("upstream batch response misses items");
        }
        List<ToolBatchResult> results = new java.util.ArrayList<>(invocations.size());
        for (int index = 0; index < invocations.size(); index++) {
            ToolInvocation invocation = invocations.get(index);
            BatchOutcome item = response.items().get(index);
            if (item == null || !invocation.toolCall().toolCallId().equals(item.toolCallId())) {
                throw invalid("upstream batch response order or tool_call_id mismatch");
            }
            ToolBatchStatus status = batchStatus(item.status());
            if (status == ToolBatchStatus.COMPLETED) {
                if (item.execution() == null
                        || item.execution().invocationId() == null
                        || item.execution().output() == null) {
                    throw invalid("upstream batch response misses invocation_id or output");
                }
                results.add(new ToolBatchResult(
                        invocation.toolCall(),
                        status,
                        new ToolResult(
                                item.execution().invocationId(),
                                http.jsonMapper()
                                        .writeValueAsString(item.execution().output())),
                        null));
            } else {
                if (item.error() == null
                        || item.error().code() == null
                        || item.error().detail() == null) {
                    throw invalid("upstream batch response misses error code or detail");
                }
                results.add(new ToolBatchResult(
                        invocation.toolCall(),
                        status,
                        null,
                        new ErrorDetail(item.error().code(), item.error().detail())));
            }
        }
        return results;
    }

    private static ToolBatchStatus batchStatus(String status) {
        try {
            return ToolBatchStatus.valueOf(status);
        } catch (IllegalArgumentException | NullPointerException e) {
            throw invalid("upstream batch response has unknown status");
        }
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

    record ExecuteToolBatchBody(
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("calls") List<ExecuteToolBatchCall> calls) {}

    record ExecuteToolBatchCall(
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("arguments") Map<String, Object> arguments,
            @JsonProperty("idempotency_key") String idempotencyKey) {}

    record BatchResponse(@JsonProperty("items") List<BatchOutcome> items) {}

    record BatchOutcome(
            @JsonProperty("tool_call_id") String toolCallId,
            @JsonProperty("status") String status,
            @JsonProperty("execution") ToolExecutionResponse execution,
            @JsonProperty("error") BatchError error) {}

    record BatchError(
            @JsonProperty("code") String code,
            @JsonProperty("detail") String detail) {}

    record ToolListResponse(@JsonProperty("items") List<ToolDefinitionBody> items) {}

    record ToolDefinitionBody(
            @JsonProperty("tool_name") String toolName,
            @JsonProperty("description") String description,
            @JsonProperty("input_schema") Map<String, Object> inputSchema) {}
}
