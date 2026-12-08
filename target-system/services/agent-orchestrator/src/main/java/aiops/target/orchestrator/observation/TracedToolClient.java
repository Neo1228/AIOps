package aiops.target.orchestrator.observation;

import static aiops.target.orchestrator.observation.GenAiAttributes.AGENT_RUN_ID;
import static aiops.target.orchestrator.observation.GenAiAttributes.ERROR_TYPE;
import static aiops.target.orchestrator.observation.GenAiAttributes.EXECUTE_TOOL;
import static aiops.target.orchestrator.observation.GenAiAttributes.NO_ERROR;
import static aiops.target.orchestrator.observation.GenAiAttributes.OPERATION_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.SERVER_SERVICE_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.TOOL_CALL_ID;
import static aiops.target.orchestrator.observation.GenAiAttributes.TOOL_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.TOOL_TYPE;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.ToolBatchResult;
import aiops.target.orchestrator.run.domain.ToolBatchStatus;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolClient;
import aiops.target.orchestrator.run.domain.ToolDefinition;
import aiops.target.orchestrator.run.domain.ToolInvocation;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/**
 * 툴 호출 스텝 관측: span {@code execute_tool {gen_ai.tool.name}} (INTERNAL)과 지표 {@code gen_ai.execute_tool.duration}
 * (design-conventions §7.1·§7.3). 툴 목록 조회는 HTTP span만 기록 (GenAI operation 아님).
 *
 * <p>하위 HTTP span(tool-runtime 호출)과 tool-runtime의 같은 이름 span이 이 span의 자손.
 */
public final class TracedToolClient implements ToolClient {

    static final String EXECUTE_TOOL_DURATION = "gen_ai.execute_tool.duration";

    private final ToolClient delegate;
    private final Tracer tracer;
    private final MeterRegistry registry;

    public TracedToolClient(ToolClient delegate, Tracer tracer, MeterRegistry registry) {
        this.delegate = Objects.requireNonNull(delegate, "delegate must not be null");
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
    }

    @Override
    public List<ToolDefinition> listTools(PropagationContext context, Duration timeout) {
        return delegate.listTools(context, timeout);
    }

    @Override
    public List<ToolBatchResult> executeTools(
            WorkspaceId workspaceId,
            AgentRunId runId,
            List<ToolInvocation> invocations,
            PropagationContext context,
            Duration timeout) {
        List<Span> spans = new ArrayList<>(invocations.size());
        List<Long> starts = new ArrayList<>(invocations.size());
        for (ToolInvocation invocation : invocations) {
            spans.add(startSpan(invocation.toolCall(), runId));
            starts.add(System.nanoTime());
        }
        try {
            List<ToolBatchResult> results = delegate.executeTools(workspaceId, runId, invocations, context, timeout);
            if (results.size() != invocations.size()) {
                throw new IllegalStateException("batch result size mismatch");
            }
            for (int index = 0; index < results.size(); index++) {
                ToolBatchResult result = results.get(index);
                String errorType = result.status() == ToolBatchStatus.COMPLETED
                        ? NO_ERROR
                        : "tool_" + result.status().name().toLowerCase(java.util.Locale.ROOT);
                finishSpan(spans.get(index), starts.get(index), result.toolCall(), errorType);
            }
            return results;
        } catch (RuntimeException e) {
            String errorType = DownstreamErrors.errorType(e);
            for (int index = 0; index < spans.size(); index++) {
                finishSpan(
                        spans.get(index),
                        starts.get(index),
                        invocations.get(index).toolCall(),
                        errorType);
            }
            throw e;
        }
    }

    private Span startSpan(ToolCall toolCall, AgentRunId runId) {
        return tracer.spanBuilder(EXECUTE_TOOL + " " + toolCall.toolName())
                .setSpanKind(SpanKind.INTERNAL)
                .setAttribute(OPERATION_NAME, EXECUTE_TOOL)
                .setAttribute(TOOL_NAME, toolCall.toolName())
                .setAttribute(TOOL_CALL_ID, toolCall.toolCallId())
                .setAttribute(TOOL_TYPE, "function")
                .setAttribute(SERVER_SERVICE_NAME, Downstream.TOOL_RUNTIME.serviceName())
                .setAttribute(AGENT_RUN_ID, runId.value().toString())
                .startSpan();
    }

    private void finishSpan(Span span, long started, ToolCall toolCall, String errorType) {
        if (!NO_ERROR.equals(errorType)) {
            span.setAttribute(ERROR_TYPE, errorType);
            span.setStatus(StatusCode.ERROR, errorType);
        }
        span.end();
        Timer.builder(EXECUTE_TOOL_DURATION)
                .description("툴 실행 지연 (agent-orchestrator → tool-runtime). error.type 빈 값 = 성공")
                .tag(OPERATION_NAME.getKey(), EXECUTE_TOOL)
                .tag(TOOL_NAME.getKey(), toolCall.toolName())
                .tag(ERROR_TYPE.getKey(), errorType)
                .publishPercentileHistogram()
                .register(registry)
                .record(Duration.ofNanos(System.nanoTime() - started));
    }

    @Override
    public ToolResult executeTool(
            WorkspaceId workspaceId,
            AgentRunId runId,
            ToolCall toolCall,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout) {
        Span span = tracer.spanBuilder(EXECUTE_TOOL + " " + toolCall.toolName())
                .setSpanKind(SpanKind.INTERNAL)
                .setAttribute(OPERATION_NAME, EXECUTE_TOOL)
                .setAttribute(TOOL_NAME, toolCall.toolName())
                .setAttribute(TOOL_CALL_ID, toolCall.toolCallId())
                .setAttribute(TOOL_TYPE, "function")
                .setAttribute(SERVER_SERVICE_NAME, Downstream.TOOL_RUNTIME.serviceName())
                .setAttribute(AGENT_RUN_ID, runId.value().toString())
                .startSpan();
        long started = System.nanoTime();
        String errorType = NO_ERROR;
        Scope scope = span.makeCurrent();
        try {
            return delegate.executeTool(workspaceId, runId, toolCall, idempotencyKey, context, timeout);
        } catch (RuntimeException e) {
            errorType = DownstreamErrors.errorType(e);
            span.setAttribute(ERROR_TYPE, errorType);
            span.setStatus(StatusCode.ERROR, errorType);
            throw e;
        } finally {
            scope.close();
            span.end();
            Timer.builder(EXECUTE_TOOL_DURATION)
                    .description("툴 실행 지연 (agent-orchestrator → tool-runtime). error.type 빈 값 = 성공")
                    .tag(OPERATION_NAME.getKey(), EXECUTE_TOOL)
                    .tag(TOOL_NAME.getKey(), toolCall.toolName())
                    .tag(ERROR_TYPE.getKey(), errorType)
                    .publishPercentileHistogram()
                    .register(registry)
                    .record(Duration.ofNanos(System.nanoTime() - started));
        }
    }
}
