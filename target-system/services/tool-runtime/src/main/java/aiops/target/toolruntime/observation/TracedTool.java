package aiops.target.toolruntime.observation;

import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * 툴 실행 관측: span {@code execute_tool {gen_ai.tool.name}} (INTERNAL, agent-orchestrator와 같은 이름)과 지표
 * {@code gen_ai.execute_tool.duration} (design-conventions §7.1·§7.3).
 *
 * <p>실행 스레드 풀 안에서 기록: 부모 span(HTTP 서버 요청)은 OpenTelemetry Java agent의 실행기 context 전파로 연결. 실행 timeout으로
 * 응답이 먼저 끝나도 span은 툴 실행 종료 시점까지 기록. {@code error.type}: 예외 클래스 이름, 성공 시 빈 값.
 */
public final class TracedTool implements Tool {

    static final String EXECUTE_TOOL = "execute_tool";
    static final String EXECUTE_TOOL_DURATION = "gen_ai.execute_tool.duration";
    static final AttributeKey<String> OPERATION_NAME = AttributeKey.stringKey("gen_ai.operation.name");
    static final AttributeKey<String> TOOL_NAME = AttributeKey.stringKey("gen_ai.tool.name");
    static final AttributeKey<String> TOOL_TYPE = AttributeKey.stringKey("gen_ai.tool.type");
    static final AttributeKey<String> ERROR_TYPE = AttributeKey.stringKey("error.type");

    private final Tool delegate;
    private final Tracer tracer;
    private final MeterRegistry registry;

    public TracedTool(Tool delegate, Tracer tracer, MeterRegistry registry) {
        this.delegate = Objects.requireNonNull(delegate, "delegate must not be null");
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
    }

    /** 툴 목록 전부를 관측 장식으로 감싼 목록. */
    public static List<Tool> traced(List<Tool> tools, Tracer tracer, MeterRegistry registry) {
        return tools.stream()
                .<Tool>map(tool -> new TracedTool(tool, tracer, registry))
                .toList();
    }

    @Override
    public ToolName name() {
        return delegate.name();
    }

    @Override
    public String description() {
        return delegate.description();
    }

    @Override
    public InputSchema inputSchema() {
        return delegate.inputSchema();
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String toolName = delegate.name().value();
        Span span = tracer.spanBuilder(EXECUTE_TOOL + " " + toolName)
                .setSpanKind(SpanKind.INTERNAL)
                .setAttribute(OPERATION_NAME, EXECUTE_TOOL)
                .setAttribute(TOOL_NAME, toolName)
                .setAttribute(TOOL_TYPE, "function")
                .startSpan();
        long started = System.nanoTime();
        String errorType = "";
        Scope scope = span.makeCurrent();
        try {
            return delegate.execute(arguments);
        } catch (RuntimeException e) {
            errorType = e.getClass().getName();
            span.setAttribute(ERROR_TYPE, errorType);
            span.setStatus(StatusCode.ERROR, errorType);
            throw e;
        } finally {
            scope.close();
            span.end();
            Timer.builder(EXECUTE_TOOL_DURATION)
                    .description("툴 실행 지연 (tool-runtime 내부 실행). error.type 빈 값 = 성공")
                    .tag(OPERATION_NAME.getKey(), EXECUTE_TOOL)
                    .tag(TOOL_NAME.getKey(), toolName)
                    .tag(ERROR_TYPE.getKey(), errorType)
                    .publishPercentileHistogram()
                    .register(registry)
                    .record(Duration.ofNanos(System.nanoTime() - started));
        }
    }
}
