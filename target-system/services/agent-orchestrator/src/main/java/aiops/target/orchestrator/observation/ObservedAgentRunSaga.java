package aiops.target.orchestrator.observation;

import static aiops.target.orchestrator.observation.GenAiAttributes.AGENT_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.AGENT_RUN_ID;
import static aiops.target.orchestrator.observation.GenAiAttributes.CONVERSATION_ID;
import static aiops.target.orchestrator.observation.GenAiAttributes.ERROR_TYPE;
import static aiops.target.orchestrator.observation.GenAiAttributes.INVOKE_AGENT;
import static aiops.target.orchestrator.observation.GenAiAttributes.NO_ERROR;
import static aiops.target.orchestrator.observation.GenAiAttributes.OPERATION_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.PROVIDER_NAME;
import static aiops.target.orchestrator.observation.GenAiAttributes.PROVIDER_OLLAMA;
import static aiops.target.orchestrator.observation.GenAiAttributes.REQUEST_MODEL;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.run.application.AgentRunSaga;
import aiops.target.orchestrator.run.application.CreateAgentRunCommand;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.ModelClient;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ToolClient;
import io.micrometer.core.instrument.DistributionSummary;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanBuilder;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import java.time.Clock;
import java.time.Duration;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import org.springframework.transaction.support.TransactionOperations;

/**
 * Agent Run 관측: span {@code invoke_agent {gen_ai.agent.name}} (INTERNAL)과 지표 {@code gen_ai.invoke_agent.duration},
 * {@code gen_ai.invoke_agent.inference_calls}, {@code gen_ai.invoke_agent.tool_calls} (design-conventions §7.1·§7.3).
 *
 * <p>사가 동작 변경 없음: {@link AgentRunSaga#createAgentRun} 전후로 span 시작·종료만 추가. 에이전트 이름은 정의 조회 결과를 이름별로
 * 보관(정의 변경은 마이그레이션 전용, 실행 중 불변).
 *
 * <p>{@code error.type}: COMPLETED 외 종료 상태의 오류 코드(FAILED·REJECTED·OUTCOME_UNKNOWN) 또는 미완료 사유(INCOMPLETE), 예외는 예외
 * 클래스 이름. span 상태 ERROR는 시스템 실패(FAILED·OUTCOME_UNKNOWN·예외)만.
 */
public class ObservedAgentRunSaga extends AgentRunSaga {

    static final String INVOKE_AGENT_DURATION = "gen_ai.invoke_agent.duration";
    static final String INFERENCE_CALLS = "gen_ai.invoke_agent.inference_calls";
    static final String TOOL_CALLS = "gen_ai.invoke_agent.tool_calls";

    private static final Set<AgentRunStatus> SYSTEM_FAILURES =
            Set.of(AgentRunStatus.FAILED, AgentRunStatus.OUTCOME_UNKNOWN);

    private final AgentDefinitionRepository agents;
    private final Tracer tracer;
    private final MeterRegistry registry;
    private final Map<AgentId, AgentDefinition> definitions = new ConcurrentHashMap<>();

    public ObservedAgentRunSaga(
            AgentDefinitionRepository agents,
            AgentRunRepository runs,
            QuotaClient quota,
            ModelClient models,
            ToolClient tools,
            TransactionOperations transactions,
            Clock clock,
            Duration runTimeout,
            Tracer tracer,
            MeterRegistry registry) {
        super(agents, runs, quota, models, tools, transactions, clock, runTimeout);
        this.agents = agents;
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
    }

    @Override
    public AgentRun createAgentRun(CreateAgentRunCommand command) {
        Optional<AgentDefinition> agent = definition(command.request().agentId());
        SpanBuilder builder = tracer.spanBuilder(agent.map(definition -> INVOKE_AGENT + " " + definition.name())
                        .orElse(INVOKE_AGENT))
                .setSpanKind(SpanKind.INTERNAL)
                .setAttribute(OPERATION_NAME, INVOKE_AGENT)
                .setAttribute(PROVIDER_NAME, PROVIDER_OLLAMA);
        agent.ifPresent(definition ->
                builder.setAttribute(AGENT_NAME, definition.name()).setAttribute(REQUEST_MODEL, definition.model()));
        if (command.request().conversationId() != null) {
            builder.setAttribute(
                    CONVERSATION_ID, command.request().conversationId().value().toString());
        }
        Span span = builder.startSpan();
        long started = System.nanoTime();
        String errorType = NO_ERROR;
        Optional<AgentRun> result = Optional.empty();
        Scope scope = span.makeCurrent();
        try {
            AgentRun run = super.createAgentRun(command);
            result = Optional.of(run);
            span.setAttribute(AGENT_RUN_ID, run.id().value().toString());
            errorType = errorType(run);
            if (!errorType.isEmpty()) {
                span.setAttribute(ERROR_TYPE, errorType);
            }
            if (SYSTEM_FAILURES.contains(run.status())) {
                span.setStatus(StatusCode.ERROR, errorType);
            }
            return run;
        } catch (RuntimeException e) {
            errorType = e.getClass().getName();
            span.setAttribute(ERROR_TYPE, errorType);
            span.setStatus(StatusCode.ERROR, errorType);
            throw e;
        } finally {
            scope.close();
            span.end();
            record(Duration.ofNanos(System.nanoTime() - started), errorType, result);
        }
    }

    private Optional<AgentDefinition> definition(AgentId id) {
        AgentDefinition cached = definitions.get(id);
        if (cached != null) {
            return Optional.of(cached);
        }
        Optional<AgentDefinition> found = agents.findById(id);
        found.ifPresent(definition -> definitions.put(id, definition));
        return found;
    }

    private static String errorType(AgentRun run) {
        if (run.status() == AgentRunStatus.COMPLETED) {
            return NO_ERROR;
        }
        return run.error()
                .map(ErrorDetail::code)
                .or(() -> run.incompleteReason().map(Enum::name))
                .orElse(run.status().name());
    }

    private void record(Duration duration, String errorType, Optional<AgentRun> run) {
        Timer.builder(INVOKE_AGENT_DURATION)
                .description("Agent Run 1건 지연 (건수 = count). error.type 빈 값 = COMPLETED")
                .tag(OPERATION_NAME.getKey(), INVOKE_AGENT)
                .tag(ERROR_TYPE.getKey(), errorType)
                .publishPercentileHistogram()
                .register(registry)
                .record(duration);
        run.ifPresent(completed -> {
            steps(INFERENCE_CALLS, "Run당 모델 호출 스텝 수").record(count(completed, AgentStepKind.MODEL_CALL));
            steps(TOOL_CALLS, "Run당 툴 호출 스텝 수").record(count(completed, AgentStepKind.TOOL_CALL));
        });
    }

    private DistributionSummary steps(String name, String description) {
        return DistributionSummary.builder(name)
                .description(description)
                .tag(OPERATION_NAME.getKey(), INVOKE_AGENT)
                .serviceLevelObjectives(1, 2, 3, 4, 5, 6, 8, 10, 15, 20)
                .register(registry);
    }

    private static long count(AgentRun run, AgentStepKind kind) {
        return run.steps().stream().filter(step -> step.kind() == kind).count();
    }
}
