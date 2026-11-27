package aiops.target.orchestrator.observation;

import static aiops.target.orchestrator.observation.GenAiAttributes.AGENT_RUN_ID;
import static aiops.target.orchestrator.observation.GenAiAttributes.CHAT;
import static aiops.target.orchestrator.observation.GenAiAttributes.ERROR_TYPE;
import static aiops.target.orchestrator.observation.GenAiAttributes.NO_ERROR;
import static aiops.target.orchestrator.observation.GenAiAttributes.OPERATION_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.PROVIDER_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.PROVIDER_OLLAMA;
import static aiops.target.orchestrator.observation.GenAiAttributes.REQUEST_MAX_TOKENS;
import static aiops.target.orchestrator.observation.GenAiAttributes.REQUEST_MODEL;
import static aiops.target.orchestrator.observation.GenAiAttributes.SERVER_SERVICE_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.USAGE_INPUT_TOKENS;
import static aiops.target.orchestrator.observation.GenAiAttributes.USAGE_OUTPUT_TOKENS;

import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.ModelCompletion;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.PropagationContext;
import io.micrometer.core.instrument.DistributionSummary;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Tags;
import io.micrometer.core.instrument.Timer;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import java.time.Duration;
import java.util.Objects;

/**
 * 모델 호출 스텝 관측: span {@code chat {gen_ai.request.model}} (CLIENT)과 지표 {@code gen_ai.client.inference.duration},
 * {@code gen_ai.client.inference.operation.input_tokens}·{@code output_tokens} (design-conventions §7.1·§7.3).
 *
 * <p>{@code gen_ai.response.model}(실제 업스트림 모델)은 llm-gateway 서버 span에 기록 (제공자 응답 헤더 {@code X-Upstream-Model}).
 * 하위 HTTP span(llm-gateway 호출)은 이 span의 자식. 실패 시 {@code error.type} = 오류 코드(예: {@code UPSTREAM_TIMEOUT}).
 */
public final class TracedModelClient implements ModelClient {

    static final String INFERENCE_DURATION = "gen_ai.client.inference.duration";
    static final String INPUT_TOKENS = "gen_ai.client.inference.operation.input_tokens";
    static final String OUTPUT_TOKENS = "gen_ai.client.inference.operation.output_tokens";

    private final ModelClient delegate;
    private final Tracer tracer;
    private final MeterRegistry registry;

    public TracedModelClient(ModelClient delegate, Tracer tracer, MeterRegistry registry) {
        this.delegate = Objects.requireNonNull(delegate, "delegate must not be null");
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
    }

    @Override
    public ModelCompletion invokeModel(
            ModelPrompt prompt, String idempotencyKey, PropagationContext context, Duration timeout) {
        Span span = tracer.spanBuilder(CHAT + " " + prompt.model())
                .setSpanKind(SpanKind.CLIENT)
                .setAttribute(OPERATION_NAME, CHAT)
                .setAttribute(PROVIDER_NAME, PROVIDER_OLLAMA)
                .setAttribute(REQUEST_MODEL, prompt.model())
                .setAttribute(REQUEST_MAX_TOKENS, (long) prompt.maxOutputTokens())
                .setAttribute(SERVER_SERVICE_NAME, Downstream.LLM_GATEWAY.serviceName())
                .setAttribute(AGENT_RUN_ID, prompt.runId().value().toString())
                .startSpan();
        long started = System.nanoTime();
        String errorType = NO_ERROR;
        Scope scope = span.makeCurrent();
        try {
            ModelCompletion completion = delegate.invokeModel(prompt, idempotencyKey, context, timeout);
            span.setAttribute(USAGE_INPUT_TOKENS, completion.usage().inputTokens());
            span.setAttribute(USAGE_OUTPUT_TOKENS, completion.usage().outputTokens());
            recordTokens(prompt.model(), completion);
            return completion;
        } catch (RuntimeException e) {
            errorType = DownstreamErrors.errorType(e);
            span.setAttribute(ERROR_TYPE, errorType);
            span.setStatus(StatusCode.ERROR, errorType);
            throw e;
        } finally {
            scope.close();
            span.end();
            Timer.builder(INFERENCE_DURATION)
                    .description("모델 호출 지연 (agent-orchestrator → llm-gateway). error.type 빈 값 = 성공")
                    .tags(tags(prompt.model()).and(ERROR_TYPE.getKey(), errorType))
                    .publishPercentileHistogram()
                    .register(registry)
                    .record(Duration.ofNanos(System.nanoTime() - started));
        }
    }

    private void recordTokens(String requestModel, ModelCompletion completion) {
        summary(INPUT_TOKENS, "호출별 입력 토큰 수", requestModel)
                .record(completion.usage().inputTokens());
        summary(OUTPUT_TOKENS, "호출별 출력 토큰 수", requestModel)
                .record(completion.usage().outputTokens());
    }

    private DistributionSummary summary(String name, String description, String requestModel) {
        return DistributionSummary.builder(name)
                .description(description)
                .tags(tags(requestModel))
                .publishPercentileHistogram()
                .minimumExpectedValue(1.0)
                .maximumExpectedValue(100_000.0)
                .register(registry);
    }

    private static Tags tags(String requestModel) {
        return Tags.of(
                OPERATION_NAME.getKey(), CHAT,
                PROVIDER_NAME.getKey(), PROVIDER_OLLAMA,
                REQUEST_MODEL.getKey(), requestModel);
    }
}
