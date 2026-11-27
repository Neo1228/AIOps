package aiops.target.orchestrator.observation;

import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.finalAnswer;
import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.toolCalls;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.tuple;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.agent.infrastructure.InMemoryAgentDefinitionRepository;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.application.CreateAgentRunCommand;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.orchestrator.run.infrastructure.RecordingToolClient;
import aiops.target.shared.kernel.IdempotencyKey;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.sdk.testing.junit5.OpenTelemetryExtension;
import io.opentelemetry.sdk.trace.data.SpanData;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;

/** GenAI span 트리(invoke_agent → chat·execute_tool)와 지표 이름·태그 검증. 사가 동작은 AgentRunSagaTests 담당. */
class GenAiObservationTests {

    @RegisterExtension
    static final OpenTelemetryExtension otel = OpenTelemetryExtension.create();

    private static final ToolCall CALCULATE = new ToolCall("call_1", "calculator", Map.of("expression", "12*7"));

    private final InMemoryAgentDefinitionRepository agents = new InMemoryAgentDefinitionRepository();
    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final RecordingModelClient models = new RecordingModelClient();
    private final RecordingToolClient tools = new RecordingToolClient();
    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();
    private ObservedAgentRunSaga saga;
    private AgentDefinition agent;

    @BeforeEach
    void setUp() {
        var tracer = otel.getOpenTelemetry().getTracer("test");
        saga = new ObservedAgentRunSaga(
                agents,
                runs,
                new RecordingQuotaClient(),
                new TracedModelClient(models, tracer, registry),
                new TracedToolClient(tools, tracer, registry),
                new InMemoryTransactions(runs),
                new FixedClock(Instant.parse("2026-11-27T10:00:00Z")),
                Duration.ofSeconds(20),
                tracer,
                registry);
        agent = agents.put(new AgentDefinition(
                new AgentId(UUID.randomUUID()),
                "assistant-basic",
                "aiops-chat-small",
                "be brief",
                List.of("calculator"),
                6,
                256,
                4000));
    }

    private AgentRun create() {
        AgentRunRequest request = new AgentRunRequest(
                new WorkspaceId(UUID.randomUUID()),
                agent.id(),
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, "what is 12 times 7?")));
        return saga.createAgentRun(new CreateAgentRunCommand(
                request, new IdempotencyKey(UUID.randomUUID().toString()), Optional.empty()));
    }

    private static SpanData span(String name) {
        return otel.getSpans().stream()
                .filter(span -> span.getName().equals(name))
                .findFirst()
                .orElseThrow(() -> new AssertionError("span not found: " + name));
    }

    @Test
    void toolCallingRunProducesInvokeAgentTreeWithChatAndExecuteToolChildren() {
        models.respond(toolCalls(new TokenUsage(120, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(150, 5)));
        tools.respond("{\"result\":\"84\"}");

        AgentRun run = create();

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        SpanData root = span("invoke_agent assistant-basic");
        assertThat(root.getKind()).isEqualTo(SpanKind.INTERNAL);
        assertThat(root.getAttributes().get(AttributeKey.stringKey("gen_ai.operation.name")))
                .isEqualTo("invoke_agent");
        assertThat(root.getAttributes().get(AttributeKey.stringKey("gen_ai.agent.name")))
                .isEqualTo("assistant-basic");
        assertThat(root.getAttributes().get(AttributeKey.stringKey("aiops.agent_run.id")))
                .isEqualTo(run.id().value().toString());
        assertThat(root.getAttributes().get(AttributeKey.stringKey("error.type")))
                .isNull();
        assertThat(otel.getSpans())
                .filteredOn(span -> !span.getSpanId().equals(root.getSpanId()))
                .extracting(SpanData::getName, SpanData::getKind, SpanData::getParentSpanId)
                .containsExactly(
                        tuple("chat aiops-chat-small", SpanKind.CLIENT, root.getSpanId()),
                        tuple("execute_tool calculator", SpanKind.INTERNAL, root.getSpanId()),
                        tuple("chat aiops-chat-small", SpanKind.CLIENT, root.getSpanId()));
        SpanData tool = span("execute_tool calculator");
        assertThat(tool.getAttributes().get(AttributeKey.stringKey("gen_ai.tool.call.id")))
                .isEqualTo("call_1");
        SpanData chat = span("chat aiops-chat-small");
        assertThat(chat.getAttributes().get(AttributeKey.longKey("gen_ai.usage.input_tokens")))
                .isEqualTo(120L);

        assertThat(registry.get(TracedModelClient.INFERENCE_DURATION)
                        .tag("gen_ai.request.model", "aiops-chat-small")
                        .tag("error.type", "")
                        .timer()
                        .count())
                .isEqualTo(2);
        assertThat(registry.get(TracedModelClient.INPUT_TOKENS).summary().totalAmount())
                .isEqualTo(270);
        assertThat(registry.get(TracedToolClient.EXECUTE_TOOL_DURATION)
                        .tag("gen_ai.tool.name", "calculator")
                        .timer()
                        .count())
                .isEqualTo(1);
        assertThat(registry.get(ObservedAgentRunSaga.INVOKE_AGENT_DURATION)
                        .tag("error.type", "")
                        .timer()
                        .count())
                .isEqualTo(1);
        assertThat(registry.get(ObservedAgentRunSaga.INFERENCE_CALLS).summary().totalAmount())
                .isEqualTo(2);
        assertThat(registry.get(ObservedAgentRunSaga.TOOL_CALLS).summary().totalAmount())
                .isEqualTo(1);
    }

    @Test
    void modelTimeoutRecordsErrorTypeOnChatAndInvokeAgentSpans() {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT, "upstream request timed out"));

        AgentRun run = create();

        assertThat(run.status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
        SpanData chat = span("chat aiops-chat-small");
        assertThat(chat.getStatus().getStatusCode()).isEqualTo(StatusCode.ERROR);
        assertThat(chat.getAttributes().get(AttributeKey.stringKey("error.type")))
                .isEqualTo("UPSTREAM_TIMEOUT");
        SpanData root = span("invoke_agent assistant-basic");
        assertThat(root.getStatus().getStatusCode()).isEqualTo(StatusCode.ERROR);
        assertThat(root.getAttributes().get(AttributeKey.stringKey("error.type")))
                .isEqualTo("UPSTREAM_TIMEOUT");
        assertThat(registry.get(TracedModelClient.INFERENCE_DURATION)
                        .tag("error.type", "UPSTREAM_TIMEOUT")
                        .timer()
                        .count())
                .isEqualTo(1);
    }
}
