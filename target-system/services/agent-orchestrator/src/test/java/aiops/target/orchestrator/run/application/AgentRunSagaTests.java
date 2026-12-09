package aiops.target.orchestrator.run.application;

import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.finalAnswer;
import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.toolCalls;
import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.truncatedAnswer;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.tuple;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.agent.domain.AgentNotFoundException;
import aiops.target.orchestrator.agent.infrastructure.InMemoryAgentDefinitionRepository;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.application.tool.RecordingToolExecutionCallback;
import aiops.target.orchestrator.run.application.tool.RecordingToolExecutionCallback.Event;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunIncompleteReason;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ModelMessage;
import aiops.target.orchestrator.run.domain.ModelMessageRole;
import aiops.target.orchestrator.run.domain.ModelPrompt;
import aiops.target.orchestrator.run.domain.ModelTool;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolBatchResult;
import aiops.target.orchestrator.run.domain.ToolBatchStatus;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.domain.ToolResult;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository.History;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.orchestrator.run.infrastructure.RecordingToolClient;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

/** 사가 흐름 검증: 하위 서비스는 Recording 테스트 대역, 저장소는 메모리 테스트 대역. */
class AgentRunSagaTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration RUN_TIMEOUT = Duration.ofSeconds(20);
    private static final ToolCall CALCULATE = new ToolCall("call_1", "calculator", Map.of("expression", "12*7"));

    private final InMemoryAgentDefinitionRepository agents = new InMemoryAgentDefinitionRepository();
    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final RecordingQuotaClient quota = new RecordingQuotaClient();
    private final RecordingModelClient models = new RecordingModelClient();
    private final RecordingToolClient tools = new RecordingToolClient();
    private final FixedClock clock = new FixedClock(T0);
    private final InMemoryTransactions transactions = new InMemoryTransactions(runs);
    private final IdempotencyKey currentKey = new IdempotencyKey("cancel-" + UUID.randomUUID());

    private AgentRunSaga saga;
    private AgentRunService service;
    private AgentDefinition toolAgent;
    private AgentDefinition plainAgent;

    @BeforeEach
    void setUp() {
        saga = new AgentRunSaga(agents, runs, quota, models, tools, transactions, clock, RUN_TIMEOUT);
        service = new AgentRunService(runs, quota, transactions, clock);
        toolAgent = agents.put(agent(List.of("calculator", "current_time"), 6));
        plainAgent = agents.put(agent(List.of(), 1));
    }

    private static AgentDefinition agent(List<String> tools, int maxSteps) {
        return new AgentDefinition(
                new AgentId(UUID.randomUUID()),
                "assistant",
                "aiops-chat-small",
                "be brief",
                tools,
                maxSteps,
                256,
                4000);
    }

    private static AgentRunRequest request(AgentDefinition agent, String content) {
        return new AgentRunRequest(
                new WorkspaceId(UUID.randomUUID()),
                agent.id(),
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, content)));
    }

    private AgentRun create(AgentRunRequest request) {
        return saga.createAgentRun(new CreateAgentRunCommand(
                request, new IdempotencyKey(UUID.randomUUID().toString()), Optional.empty()));
    }

    private AgentRun create(AgentDefinition agent) {
        return create(request(agent, "what is 12 times 7?"));
    }

    private AgentRun stored(AgentRun run) {
        return runs.findById(run.id()).orElseThrow();
    }

    private List<String> statusHistory(AgentRun run) {
        return runs.runHistory(run.id()).stream().map(History::to).toList();
    }

    private static DownstreamFailedException failure(Downstream downstream, DownstreamFailure failure) {
        return new DownstreamFailedException(downstream, failure, "upstream request timed out");
    }

    @Test
    void completesRunWithoutToolsAndCapturesActualUsage() {
        models.respond(finalAnswer("hello", new TokenUsage(100, 20)));

        AgentRun run = create(request(plainAgent, "hi"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(run.output()).contains("hello");
        assertThat(stored(run).status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(statusHistory(run)).containsExactly("QUEUED", "QUOTA_RESERVED", "IN_PROGRESS", "COMPLETED");
        assertThat(quota.reservations).singleElement().satisfies(reservation -> {
            assertThat(reservation.runId()).isEqualTo(run.id());
            assertThat(reservation.requestedTokens()).isEqualTo(4000);
            assertThat(reservation.idempotencyKey()).isEqualTo("agent-run-" + run.id());
            assertThat(reservation.timeout()).isEqualTo(RUN_TIMEOUT);
        });
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(100, 20));
        assertThat(quota.released).isEmpty();
        assertThat(tools.listCalls).hasValue(0);
        ModelPrompt prompt = models.invocations.getFirst().prompt();
        assertThat(prompt.model()).isEqualTo("aiops-chat-small");
        assertThat(prompt.tools()).isEmpty();
        assertThat(prompt.maxOutputTokens()).isEqualTo(256);
        assertThat(prompt.messages())
                .extracting(ModelMessage::role, ModelMessage::content)
                .containsExactly(tuple(ModelMessageRole.SYSTEM, "be brief"), tuple(ModelMessageRole.USER, "hi"));
        AgentStep step = stored(run).steps().getFirst();
        assertThat(step.kind()).isEqualTo(AgentStepKind.MODEL_CALL);
        assertThat(step.status()).isEqualTo(AgentStepStatus.COMPLETED);
        assertThat(step.model()).contains("aiops-chat-small");
        assertThat(models.invocations.getFirst().idempotencyKey())
                .isEqualTo(step.id().toString());
    }

    @Test
    void sendsCombinedToolReminderForArithmeticAndCurrentTime() {
        models.respond(finalAnswer("계산 전 확인", new TokenUsage(100, 10)))
                .respond(finalAnswer("완료", new TokenUsage(100, 10)))
                .respond(finalAnswer("완료", new TokenUsage(100, 10)));

        AgentRun run = create(request(toolAgent, "현재 시각과 12*7 계산"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        List<ModelMessage> second = models.invocations.get(1).prompt().messages();
        assertThat(second)
                .filteredOn(message -> message.role() == ModelMessageRole.SYSTEM)
                .extracting(ModelMessage::content)
                .anySatisfy(
                        content -> assertThat(content).contains("calculator").contains("current_time"));
    }

    @Test
    void executesToolCallsAndReturnsResultsToModel() {
        models.respond(toolCalls(new TokenUsage(120, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(150, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(run.output()).contains("84");
        assertThat(stored(run).steps())
                .extracting(AgentStep::sequence, AgentStep::kind, AgentStep::status)
                .containsExactly(
                        tuple(1, AgentStepKind.MODEL_CALL, AgentStepStatus.COMPLETED),
                        tuple(2, AgentStepKind.TOOL_CALL, AgentStepStatus.COMPLETED),
                        tuple(3, AgentStepKind.MODEL_CALL, AgentStepStatus.COMPLETED));
        assertThat(stored(run).steps().get(1).toolName()).contains("calculator");
        assertThat(stored(run).steps().get(1).invocationId()).isPresent();
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(270, 15));
        assertThat(models.invocations.getFirst().prompt().tools())
                .extracting(ModelTool::toolName)
                .containsExactly("calculator", "current_time");
        List<ModelMessage> second = models.invocations.get(1).prompt().messages();
        assertThat(second).hasSize(4);
        assertThat(second.get(2).role()).isEqualTo(ModelMessageRole.ASSISTANT);
        assertThat(second.get(2).toolCalls()).containsExactly(CALCULATE);
        assertThat(second.get(3).role()).isEqualTo(ModelMessageRole.TOOL);
        assertThat(second.get(3).toolCallId()).isEqualTo("call_1");
        assertThat(second.get(3).content()).contains("\"result\":\"84\"");
        assertThat(tools.executions.getFirst().idempotencyKey())
                .isEqualTo(stored(run).steps().get(1).id().toString());
    }

    @Test
    void executesExternalMcpCatalogTool() {
        ToolCall catalog = new ToolCall("call_catalog", "mcp_catalog_service_list", Map.of());
        AgentDefinition catalogAgent = agents.put(agent(List.of("mcp_catalog_service_list"), 6));
        models.respond(toolCalls(new TokenUsage(100, 10), catalog))
                .respond(finalAnswer("usage-service is degraded", new TokenUsage(50, 5)));
        tools.respond("{\"items\":[{\"service\":\"usage-service\",\"status\":\"DEGRADED\"}]}");

        AgentRun run = create(request(catalogAgent, "서비스 상태 알려줘"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions)
                .singleElement()
                .satisfies(
                        execution -> assertThat(execution.toolCall().toolName()).isEqualTo("mcp_catalog_service_list"));
        assertThat(stored(run).steps())
                .filteredOn(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .extracting(AgentStep::status)
                .containsExactly(AgentStepStatus.COMPLETED);
        assertThat(models.invocations.getFirst().prompt().tools())
                .extracting(ModelTool::toolName)
                .contains("mcp_catalog_service_list");
    }

    @Test
    void executesMultipleToolCallsInOneBatchAndPreservesResultOrder() {
        ToolCall currentTime = new ToolCall("call_time", "current_time", Map.of());
        models.respond(toolCalls(new TokenUsage(120, 10), CALCULATE, currentTime))
                .respond(finalAnswer("84 and 10:00", new TokenUsage(150, 5)));
        tools.respondBatch(List.of(
                completed(CALCULATE, "{\"result\":\"84\"}"),
                completed(currentTime, "{\"time\":\"2026-11-27T10:00:00Z\"}")));

        AgentRun run = create(request(toolAgent, "계산기와 현재 시각 알려줘"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.batchExecutions).hasSize(1);
        assertThat(tools.batchExecutions.getFirst().invocations())
                .extracting(invocation -> invocation.toolCall().toolCallId())
                .containsExactly("call_1", "call_time");
        assertThat(stored(run).steps())
                .filteredOn(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .extracting(AgentStep::status)
                .containsOnly(AgentStepStatus.COMPLETED);
        assertThat(models.invocations.get(1).prompt().messages())
                .filteredOn(message -> message.role() == ModelMessageRole.TOOL)
                .extracting(ModelMessage::toolCallId)
                .containsExactly("call_1", "call_time");
    }

    @Test
    void batchKeepsPolicyRejectionAndExecutesRemainingCall() {
        AgentDefinition mixed = agents.put(agent(List.of("calculator", "knowledge_search"), 6));
        ToolCall wrong = new ToolCall("call_search", "knowledge_search", Map.of("query", "12*7"));
        models.respond(toolCalls(new TokenUsage(100, 10), wrong, CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respondBatch(List.of(completed(CALCULATE, "{\"result\":\"84\"}")));

        AgentRun run = create(request(mixed, "12*7을 계산해"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.batchExecutions)
                .singleElement()
                .satisfies(batch -> assertThat(batch.invocations())
                        .extracting(invocation -> invocation.toolCall().toolCallId())
                        .containsExactly("call_1"));
        assertThat(stored(run).steps())
                .filteredOn(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .extracting(AgentStep::status)
                .containsExactly(AgentStepStatus.FAILED, AgentStepStatus.COMPLETED);
        assertThat(models.invocations.get(1).prompt().messages())
                .filteredOn(message -> message.role() == ModelMessageRole.TOOL)
                .extracting(ModelMessage::toolCallId)
                .containsExactly("call_search", "call_1");
    }

    @Test
    void batchRequestFailureFailsRunAndMarksExecutableSteps() {
        ToolCall second = new ToolCall("call_2", "calculator", Map.of("expression", "2+2"));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE, second));
        tools.failBatch(failure(Downstream.TOOL_RUNTIME, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(request(toolAgent, "계산기로 계산해"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo(ErrorDetail.UPSTREAM_TIMEOUT));
        assertThat(stored(run).steps())
                .filteredOn(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .extracting(AgentStep::status)
                .containsOnly(AgentStepStatus.TIMED_OUT);
        assertThat(quota.released).contains(run.reservationId().orElseThrow());
    }

    private static ToolBatchResult completed(ToolCall call, String output) {
        return new ToolBatchResult(call, ToolBatchStatus.COMPLETED, new ToolResult(UUID.randomUUID(), output), null);
    }

    @Test
    void recordsToolExecutionCallbackForSuccessfulToolCall() {
        RecordingToolExecutionCallback callbacks = new RecordingToolExecutionCallback();
        saga = new AgentRunSaga(agents, runs, quota, models, tools, transactions, clock, RUN_TIMEOUT, callbacks);
        models.respond(toolCalls(new TokenUsage(120, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(150, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(toolAgent);

        String stepId = stored(run).steps().stream()
                .filter(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .findFirst()
                .orElseThrow()
                .id()
                .toString();
        assertThat(callbacks.events())
                .extracting(Event::phase, Event::stepId, Event::ok)
                .containsExactly(tuple("start", stepId, null), tuple("result", stepId, true));
        assertThat(callbacks.events().get(1).detail()).contains("\"result\":\"84\"");
        assertThat(callbacks.events())
                .allSatisfy(event -> assertThat(event.call()).isEqualTo(CALCULATE));
    }

    @Test
    void recordsToolExecutionCallbackForPolicyRejectedCall() {
        RecordingToolExecutionCallback callbacks = new RecordingToolExecutionCallback();
        saga = new AgentRunSaga(agents, runs, quota, models, tools, transactions, clock, RUN_TIMEOUT, callbacks);
        AgentDefinition mixed = agents.put(agent(List.of("calculator", "knowledge_search"), 6));
        ToolCall wrong = new ToolCall("call_search", "knowledge_search", Map.of("query", "12*7"));
        models.respond(toolCalls(new TokenUsage(100, 10), wrong))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        create(request(mixed, "12*7을 계산해"));

        assertThat(callbacks.events())
                .extracting(Event::phase, Event::call, Event::ok, Event::detail)
                .containsExactly(
                        tuple("start", wrong, null, null),
                        tuple("result", wrong, false, ErrorDetail.TOOL_SELECTION_REJECTED),
                        tuple("start", CALCULATE, null, null),
                        tuple("result", CALCULATE, true, "{\"expression\":\"12*7\",\"result\":\"84\"}"));
    }

    @Test
    void remindsModelToUseCalculatorForArithmeticAnswer() {
        models.respond(finalAnswer("84", new TokenUsage(50, 5)))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(request(toolAgent, "12*7"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        assertThat(models.invocations).hasSize(3);
        assertThat(models.invocations.get(1).prompt().messages())
                .anySatisfy(message -> assertThat(message.role()).isEqualTo(ModelMessageRole.SYSTEM));
    }

    @Test
    void rejectsKnowledgeSearchForArithmeticAndRetriesCalculator() {
        AgentDefinition mixed = agents.put(agent(List.of("calculator", "knowledge_search"), 6));
        ToolCall wrong = new ToolCall("call_search", "knowledge_search", Map.of("query", "12*7"));
        models.respond(toolCalls(new TokenUsage(100, 10), wrong))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(request(mixed, "12*7을 계산해"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        assertThat(tools.executions.getFirst().toolCall().toolName()).isEqualTo("calculator");
        assertThat(stored(run).steps())
                .filteredOn(step -> step.kind() == AgentStepKind.TOOL_CALL)
                .extracting(AgentStep::status)
                .containsExactly(AgentStepStatus.FAILED, AgentStepStatus.COMPLETED);
    }

    @Test
    void rejectsWrongToolForKoreanDivisionPhrase() {
        AgentDefinition mixed = agents.put(agent(List.of("calculator", "knowledge_search"), 6));
        ToolCall wrong = new ToolCall("call_search", "knowledge_search", Map.of("query", "5/0"));
        ToolCall divide = new ToolCall("call_div", "calculator", Map.of("expression", "5/0"));
        models.respond(toolCalls(new TokenUsage(100, 10), wrong))
                .respond(toolCalls(new TokenUsage(100, 10), divide))
                .respond(finalAnswer("정의되지 않습니다", new TokenUsage(50, 5)));
        tools.respond("{\"error\":\"division by zero\"}");

        AgentRun run = create(request(mixed, "5를 0으로 나누는 계산을 시도해"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        assertThat(tools.executions.getFirst().toolCall().toolName()).isEqualTo("calculator");
    }

    @Test
    void remindsCalculatorForKoreanArithmetic() {
        models.respond(finalAnswer("84", new TokenUsage(50, 5)))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(request(toolAgent, "12 곱하기 7은?"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        assertThat(models.invocations).hasSize(3);
    }

    @Test
    void remindsCurrentTimeToolForTimeQuestion() {
        ToolCall currentTime = new ToolCall("call_time", "current_time", Map.of());
        models.respond(finalAnswer("2026-12-08T00:00:00Z", new TokenUsage(50, 5)))
                .respond(toolCalls(new TokenUsage(100, 10), currentTime))
                .respond(finalAnswer("2026-12-08T00:00:00Z", new TokenUsage(50, 5)));
        tools.respond("{\"time\":\"2026-12-08T00:00:00Z\"}");

        AgentRun run = create(request(toolAgent, "현재 시각 알려줘"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        assertThat(tools.executions.getFirst().toolCall().toolName()).isEqualTo("current_time");
    }

    @Test
    void doesNotRemindWhenUserMentionsYearWithoutTimeQuestion() {
        models.respond(finalAnswer("정책 문서를 확인하세요", new TokenUsage(50, 5)));

        AgentRun run = create(request(toolAgent, "2026년 정책 알려줘"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(models.invocations).hasSize(1);
        assertThat(tools.executions).isEmpty();
    }

    @Test
    void reusesIdenticalToolCallWithoutExecutingAgain() {
        ToolCall repeated = new ToolCall("call_2", "calculator", Map.of("expression", "12*7"));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(100, 10), repeated))
                .respond(finalAnswer("84", new TokenUsage(50, 5)));
        tools.respond("{\"expression\":\"12*7\",\"result\":\"84\"}");

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).hasSize(1);
        List<ModelMessage> third = models.invocations.get(2).prompt().messages();
        assertThat(third)
                .filteredOn(message -> message.role() == ModelMessageRole.TOOL)
                .extracting(ModelMessage::toolCallId, ModelMessage::content)
                .containsExactly(
                        tuple("call_1", "{\"expression\":\"12*7\",\"result\":\"84\"}"),
                        tuple("call_2", "{\"expression\":\"12*7\",\"result\":\"84\"}"));
    }

    @Test
    void finalizesWithToolLessModelCallWhenMaxStepsExceededAfterToolResults() {
        AgentDefinition limited = agents.put(agent(List.of("calculator"), 3));
        ToolCall repeated = new ToolCall("call_2", "calculator", Map.of("expression", "12*7"));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(100, 10), repeated))
                .respond(finalAnswer("12*7 = 84. 나머지는 단계 한도로 조회하지 못했습니다.", new TokenUsage(150, 30)));
        tools.respond("{\"result\":\"84\"}");

        AgentRun run = create(limited);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.output()).contains("12*7 = 84. 나머지는 단계 한도로 조회하지 못했습니다.");
        assertThat(run.error()).isEmpty();
        AgentRun saved = stored(run);
        assertThat(saved.steps()).hasSize(4);
        assertThat(saved.steps().getLast().kind()).isEqualTo(AgentStepKind.MODEL_CALL);
        assertThat(saved.steps().getLast().status()).isEqualTo(AgentStepStatus.COMPLETED);
        assertThat(models.invocations).hasSize(3);
        ModelPrompt finalPrompt = models.invocations.getLast().prompt();
        assertThat(finalPrompt.tools()).isEmpty();
        assertThat(finalPrompt.messages().getLast().role()).isEqualTo(ModelMessageRole.SYSTEM);
        assertThat(finalPrompt.messages().getLast().content()).isEqualTo(AgentRunSaga.STEP_LIMIT_INSTRUCTION);
        assertThat(finalPrompt.messages())
                .filteredOn(message -> message.role() == ModelMessageRole.TOOL)
                .extracting(ModelMessage::toolCallId)
                .containsExactly("call_1", "call_2");
        assertThat(models.invocations.getFirst().prompt().tools()).isNotEmpty();
        // 실제 사용량(최종 호출 포함) 확정, 해제 없음
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(350, 50));
        assertThat(quota.released).isEmpty();
        assertThat(runs.runHistory(run.id()).getLast().reason()).isEqualTo("MAX_STEPS_EXCEEDED");
    }

    @Test
    void keepsIncompleteWithoutOutputWhenStepLimitFinalizationFails() {
        AgentDefinition limited = agents.put(agent(List.of("calculator"), 3));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .fail(failure(Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT));
        tools.respond("{\"result\":\"84\"}");

        AgentRun run = create(limited);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.output()).isEmpty();
        assertThat(run.error()).isEmpty();
        AgentRun saved = stored(run);
        assertThat(saved.steps()).hasSize(4);
        assertThat(saved.steps().getLast().status()).isEqualTo(AgentStepStatus.TIMED_OUT);
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(200, 20));
        assertThat(quota.released).isEmpty();
    }

    @Test
    void keepsIncompleteWithoutOutputWhenStepLimitFinalizationReturnsBlankOrToolCalls() {
        AgentDefinition limited = agents.put(agent(List.of("calculator"), 3));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("  ", new TokenUsage(150, 1)));
        tools.respond("{\"result\":\"84\"}");

        AgentRun blank = create(limited);

        assertThat(blank.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(blank.output()).isEmpty();
        assertThat(stored(blank).steps()).hasSize(4);
        assertThat(quota.captured).containsEntry(blank.reservationId().orElseThrow(), new TokenUsage(350, 21));

        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(toolCalls(new TokenUsage(150, 5), CALCULATE));
        tools.respond("{\"result\":\"84\"}");

        AgentRun stillCalling = create(limited);

        assertThat(stillCalling.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(stillCalling.output()).isEmpty();
        assertThat(stored(stillCalling).steps()).hasSize(4);
    }

    @Test
    void doesNotCallModelAgainWhenStepLimitIsReachedWithoutToolResults() {
        AgentDefinition limited = agents.put(agent(List.of("calculator"), 1));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE));

        AgentRun run = create(limited);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.output()).isEmpty();
        assertThat(stored(run).steps()).hasSize(1);
        assertThat(models.invocations).hasSize(1);
        assertThat(tools.executions).isEmpty();
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(100, 10));
    }

    @Test
    void pairsToolCallsCutOffByStepLimitWithNotExecutedResultsInFinalPrompt() {
        AgentDefinition limited = agents.put(agent(List.of("calculator"), 2));
        ToolCall second = new ToolCall("call_2", "calculator", Map.of("expression", "1+1"));
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE, second))
                .respond(finalAnswer("partial", new TokenUsage(10, 1)));
        tools.respond("{\"result\":\"84\"}");

        AgentRun run = create(limited);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.output()).contains("partial");
        assertThat(tools.executions).hasSize(1);
        assertThat(models.invocations).hasSize(2);
        assertThat(stored(run).steps()).hasSize(3);
        assertThat(models.invocations.getLast().prompt().messages())
                .filteredOn(message -> message.role() == ModelMessageRole.TOOL)
                .extracting(ModelMessage::toolCallId, ModelMessage::content)
                .containsExactly(
                        tuple("call_1", "{\"result\":\"84\"}"), tuple("call_2", AgentRunSaga.STEP_LIMIT_TOOL_RESULT));
    }

    @Test
    void marksRunIncompleteWithTruncatedOutputAndCapturesUsageWhenOutputLimitIsReached() {
        models.respond(truncatedAnswer("partial ans", new TokenUsage(100, 256)));

        AgentRun run = create(request(plainAgent, "hi"));

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED);
        assertThat(run.output()).contains("partial ans");
        assertThat(run.error()).isEmpty();
        assertThat(stored(run).status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(stored(run).steps())
                .singleElement()
                .satisfies(step -> assertThat(step.status()).isEqualTo(AgentStepStatus.COMPLETED));
        assertThat(quota.captured).containsEntry(run.reservationId().orElseThrow(), new TokenUsage(100, 256));
        assertThat(quota.released).isEmpty();
        assertThat(statusHistory(run)).containsExactly("QUEUED", "QUOTA_RESERVED", "IN_PROGRESS", "INCOMPLETE");
        assertThat(runs.runHistory(run.id()).getLast().reason()).isEqualTo("OUTPUT_LIMIT_REACHED");
    }

    @Test
    void rejectsRunWhenQuotaIsExhausted() {
        quota.failReserve(new DownstreamRejectedException(
                Downstream.USAGE_SERVICE, "QUOTA_EXCEEDED", 429, "workspace quota exceeded"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.REJECTED);
        assertThat(run.error()).hasValueSatisfying(error -> {
            assertThat(error.code()).isEqualTo("QUOTA_EXCEEDED");
            assertThat(error.message()).isEqualTo("workspace quota exceeded");
        });
        assertThat(run.reservationId()).isEmpty();
        assertThat(models.invocations).isEmpty();
        assertThat(quota.released).isEmpty();
        assertThat(statusHistory(run)).containsExactly("QUEUED", "REJECTED");
    }

    @Test
    void failsRunWhenUnexpectedQuotaRejectionArrives() {
        quota.failReserve(new DownstreamRejectedException(
                Downstream.USAGE_SERVICE, "INVALID_REQUEST", 400, "request does not match the API contract"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_UNAVAILABLE"));
    }

    @Test
    void failsRunWithoutCompensationWhenReservationTimesOut() {
        quota.failReserve(failure(Downstream.USAGE_SERVICE, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_TIMEOUT"));
        assertThat(quota.released).isEmpty();
        assertThat(statusHistory(run)).containsExactly("QUEUED", "FAILED");
    }

    @Test
    void marksOutcomeUnknownAndKeepsReservationWhenModelCallTimesOut() {
        models.fail(failure(Downstream.LLM_GATEWAY, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_TIMEOUT"));
        assertThat(run.completedAt()).isEmpty();
        assertThat(stored(run).steps()).singleElement().satisfies(step -> {
            assertThat(step.status()).isEqualTo(AgentStepStatus.TIMED_OUT);
            assertThat(step.error())
                    .hasValueSatisfying(e -> assertThat(e.code()).isEqualTo("UPSTREAM_TIMEOUT"));
        });
        assertThat(models.invocations).hasSize(1);
        assertThat(quota.released).isEmpty();
        assertThat(quota.captured).isEmpty();
    }

    @Test
    void marksOutcomeUnknownWhenModelResponseIsLost() {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.NO_RESPONSE, "upstream connection closed without response"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_UNAVAILABLE"));
        assertThat(stored(run).steps().getFirst().status()).isEqualTo(AgentStepStatus.FAILED);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void failsRunAndReleasesReservationWhenModelGatewayRespondsWithError() {
        models.fail(new DownstreamFailedException(
                Downstream.LLM_GATEWAY, DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 502"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error()).hasValueSatisfying(error -> {
            assertThat(error.code()).isEqualTo("UPSTREAM_UNAVAILABLE");
            assertThat(error.message()).doesNotContain("llm-gateway");
        });
        assertThat(stored(run).steps().getFirst().status()).isEqualTo(AgentStepStatus.FAILED);
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
        assertThat(quota.captured).isEmpty();
    }

    @Test
    void failsRunAndReleasesReservationWhenToolExecutionFails() {
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE));
        tools.fail(new DownstreamFailedException(
                Downstream.TOOL_RUNTIME, DownstreamFailure.ERROR_RESPONSE, "upstream responded with status 502"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_UNAVAILABLE"));
        assertThat(stored(run).steps().get(1).status()).isEqualTo(AgentStepStatus.FAILED);
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
    }

    @Test
    void failsRunWithTimeoutWhenToolExecutionTimesOut() {
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE));
        tools.fail(failure(Downstream.TOOL_RUNTIME, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("UPSTREAM_TIMEOUT"));
        assertThat(stored(run).steps().get(1).status()).isEqualTo(AgentStepStatus.TIMED_OUT);
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
    }

    @Test
    void returnsToolRejectionToModelAndContinues() {
        models.respond(toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("cannot compute", new TokenUsage(120, 5)))
                .respond(finalAnswer("cannot compute", new TokenUsage(120, 5)));
        tools.fail(new DownstreamRejectedException(
                Downstream.TOOL_RUNTIME, "INVALID_TOOL_INPUT", 422, "expression: division by zero"));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(stored(run).steps().get(1).status()).isEqualTo(AgentStepStatus.FAILED);
        assertThat(stored(run).steps().get(1).error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("INVALID_TOOL_INPUT"));
        ModelMessage toolMessage = models.invocations.get(1).prompt().messages().getLast();
        assertThat(toolMessage.role()).isEqualTo(ModelMessageRole.TOOL);
        assertThat(toolMessage.content()).isEqualTo("tool error INVALID_TOOL_INPUT: expression: division by zero");
    }

    @Test
    void refusesToolOutsideAgentDefinitionWithoutCallingToolRuntime() {
        ToolCall search = new ToolCall("call_9", "knowledge_search", Map.of("query", "quota"));
        models.respond(toolCalls(new TokenUsage(100, 10), search))
                .respond(finalAnswer("ok", new TokenUsage(1, 1)))
                .respond(finalAnswer("ok", new TokenUsage(1, 1)));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(tools.executions).isEmpty();
        assertThat(stored(run).steps().get(1).error())
                .hasValueSatisfying(error -> assertThat(error.code()).isEqualTo("TOOL_NOT_FOUND"));
    }

    @Test
    void failsRunAndReleasesWhenToolListIsUnavailable() {
        tools.failList(failure(Downstream.TOOL_RUNTIME, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(statusHistory(run)).containsExactly("QUEUED", "QUOTA_RESERVED", "FAILED");
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
        assertThat(models.invocations).isEmpty();
    }

    @Test
    void failsRunWhenDeadlineExpiresBetweenSteps() {
        models.respondAfter(
                () -> clock.advance(RUN_TIMEOUT.plusSeconds(1)), toolCalls(new TokenUsage(100, 10), CALCULATE));

        AgentRun run = create(toolAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error()).hasValueSatisfying(error -> {
            assertThat(error.code()).isEqualTo("UPSTREAM_TIMEOUT");
            assertThat(error.message()).isEqualTo("agent run deadline exceeded");
        });
        assertThat(tools.executions).isEmpty();
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
    }

    @Test
    void passesRemainingRunTimeAsCallTimeout() {
        models.respondAfter(() -> clock.advance(Duration.ofSeconds(8)), toolCalls(new TokenUsage(100, 10), CALCULATE))
                .respond(finalAnswer("84", new TokenUsage(1, 1)));
        tools.respond("{}");

        create(toolAgent);

        assertThat(models.invocations.getFirst().timeout()).isEqualTo(RUN_TIMEOUT);
        assertThat(tools.executions.getFirst().timeout()).isEqualTo(Duration.ofSeconds(12));
        assertThat(models.invocations.get(1).timeout()).isEqualTo(Duration.ofSeconds(12));
    }

    @Test
    void cancellationDuringModelCallStopsRunWithoutCapture() {
        AtomicReference<AgentRun> cancelled = new AtomicReference<>();
        models.respondAfter(
                () -> {
                    AgentRunId runId =
                            runs.findByIdempotencyKey(currentKey).orElseThrow().id();
                    cancelled.set(service.cancelAgentRun(runId, Optional.empty()));
                },
                toolCalls(new TokenUsage(100, 10), CALCULATE));

        AgentRun run =
                saga.createAgentRun(new CreateAgentRunCommand(request(toolAgent, "q"), currentKey, Optional.empty()));

        assertThat(cancelled.get().status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(run.status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(stored(run).status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(stored(run).steps())
                .singleElement()
                .satisfies(step -> assertThat(step.status()).isEqualTo(AgentStepStatus.COMPLETED));
        assertThat(tools.executions).isEmpty();
        assertThat(models.invocations).hasSize(1);
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
        assertThat(quota.captured).isEmpty();
    }

    @Test
    void cancellationDuringReservationReleasesUnsavedReservation() {
        quota.beforeReserveReturns(() -> service.cancelAgentRun(
                runs.findByIdempotencyKey(currentKey).orElseThrow().id(), Optional.empty()));

        AgentRun run =
                saga.createAgentRun(new CreateAgentRunCommand(request(toolAgent, "q"), currentKey, Optional.empty()));

        assertThat(run.status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(run.reservationId()).isEmpty();
        assertThat(quota.released).containsExactly(quota.reservations.getFirst().reservationId());
        assertThat(models.invocations).isEmpty();
    }

    @Test
    void replaysFinishedRunForSameKeyAndBody() {
        models.respond(finalAnswer("hello", new TokenUsage(10, 2)));
        AgentRunRequest request = request(plainAgent, "hi");
        CreateAgentRunCommand command =
                new CreateAgentRunCommand(request, new IdempotencyKey("same-key"), Optional.empty());

        AgentRun first = saga.createAgentRun(command);
        AgentRun second = saga.createAgentRun(command);

        assertThat(second.id()).isEqualTo(first.id());
        assertThat(second.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(models.invocations).hasSize(1);
        assertThat(runs.runCount()).isEqualTo(1);
        assertThatThrownBy(() -> saga.createAgentRun(new CreateAgentRunCommand(
                        request(plainAgent, "other"), new IdempotencyKey("same-key"), Optional.empty())))
                .isInstanceOf(IdempotencyKeyReusedException.class);
    }

    @Test
    void rejectsSameKeyWhileRunIsInProgress() {
        AgentRunRequest request = request(plainAgent, "hi");
        IdempotencyKey key = new IdempotencyKey("busy-key");
        runs.add(AgentRun.queue(AgentRunId.newId(), request, key, T0), "createAgentRun");

        assertThatThrownBy(() -> saga.createAgentRun(new CreateAgentRunCommand(request, key, Optional.empty())))
                .isInstanceOf(IdempotencyRequestInProgressException.class);
    }

    @Test
    void rejectsUnknownAgentWithoutCreatingRun() {
        AgentDefinition unknown = agent(List.of(), 1);

        assertThatThrownBy(() -> create(unknown)).isInstanceOf(AgentNotFoundException.class);
        assertThat(runs.runCount()).isZero();
        assertThat(quota.reservations).isEmpty();
    }

    @Test
    void completesRunEvenWhenCaptureFails() {
        models.respond(finalAnswer("hello", new TokenUsage(10, 2)));
        quota.failCapture(failure(Downstream.USAGE_SERVICE, DownstreamFailure.TIMED_OUT));

        AgentRun run = create(plainAgent);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(stored(run).status()).isEqualTo(AgentRunStatus.COMPLETED);
    }

    @Test
    void failsRunAndReleasesWhenUnexpectedErrorOccurs() {
        models.fail(new IllegalStateException("broken"));

        assertThatThrownBy(() -> create(toolAgent)).isInstanceOf(IllegalStateException.class);

        assertThat(quota.reservations).singleElement().satisfies(reservation -> {
            AgentRun failed = runs.findById(reservation.runId()).orElseThrow();
            assertThat(failed.status()).isEqualTo(AgentRunStatus.FAILED);
            assertThat(failed.error())
                    .hasValueSatisfying(e -> assertThat(e.code()).isEqualTo("INTERNAL_ERROR"));
            assertThat(quota.released).containsExactly(reservation.reservationId());
        });
    }
}
