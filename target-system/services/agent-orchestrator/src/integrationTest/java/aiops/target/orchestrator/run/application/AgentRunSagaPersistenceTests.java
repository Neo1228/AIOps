package aiops.target.orchestrator.run.application;

import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.finalAnswer;
import static aiops.target.orchestrator.run.infrastructure.RecordingModelClient.toolCalls;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.OrchestratorDatabaseTest;
import aiops.target.orchestrator.TestRuns;
import aiops.target.orchestrator.agent.infrastructure.JdbcAgentDefinitionRepository;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStepKind;
import aiops.target.orchestrator.run.domain.IdempotencyKey;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.ToolCall;
import aiops.target.orchestrator.run.infrastructure.JdbcAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingModelClient;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.orchestrator.run.infrastructure.RecordingToolClient;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.transaction.support.TransactionOperations;

/** 사가 + JDBC 저장소 + 실제 트랜잭션 조합. 하위 서비스는 Recording 테스트 대역. */
@OrchestratorDatabaseTest
class AgentRunSagaPersistenceTests {

    @Autowired
    JdbcAgentDefinitionRepository agents;

    @Autowired
    JdbcAgentRunRepository runs;

    @Autowired
    TransactionOperations transactions;

    @Autowired
    JdbcClient jdbcClient;

    TestRuns testRuns;
    RecordingQuotaClient quota;
    RecordingModelClient models;
    RecordingToolClient tools;
    AgentRunSaga saga;

    @BeforeEach
    void setUp() {
        testRuns = new TestRuns(jdbcClient);
        quota = new RecordingQuotaClient();
        models = new RecordingModelClient();
        tools = new RecordingToolClient();
        saga = new AgentRunSaga(
                agents, runs, quota, models, tools, transactions, Clock.systemUTC(), Duration.ofSeconds(20));
    }

    @AfterEach
    void cleanUp() {
        testRuns.deleteAll();
    }

    @Test
    void toolLoopRunIsPersistedWithStepsAndHistory() {
        models.respond(toolCalls(
                        new TokenUsage(120, 10), new ToolCall("call_1", "calculator", Map.of("expression", "12*7"))))
                .respond(finalAnswer("84", new TokenUsage(150, 4)));
        tools.respond("{\"result\":\"84\"}");

        AgentRun run = saga.createAgentRun(new CreateAgentRunCommand(
                testRuns.request("what is 12*7?"), new IdempotencyKey("it-" + UUID.randomUUID()), Optional.empty()));

        AgentRun stored = runs.findById(run.id()).orElseThrow();
        assertThat(stored.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(stored.output()).contains("84");
        assertThat(stored.usage()).isEqualTo(new TokenUsage(270, 14));
        assertThat(stored.steps())
                .extracting(step -> step.kind())
                .containsExactly(AgentStepKind.MODEL_CALL, AgentStepKind.TOOL_CALL, AgentStepKind.MODEL_CALL);
        assertThat(jdbcClient
                        .sql("SELECT to_status FROM agent_run_status_history WHERE run_id = :id ORDER BY id")
                        .param("id", run.id().value())
                        .query(String.class)
                        .list())
                .containsExactly("QUEUED", "QUOTA_RESERVED", "IN_PROGRESS", "COMPLETED");
        assertThat(quota.captured).containsEntry(stored.reservationId().orElseThrow(), new TokenUsage(270, 14));
    }

    @Test
    void concurrentRequestsWithSameKeyExecuteOnce() throws Exception {
        CountDownLatch modelEntered = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        models.respondAfter(
                () -> {
                    modelEntered.countDown();
                    await(release);
                },
                finalAnswer("hello", new TokenUsage(10, 2)));
        CreateAgentRunCommand command = new CreateAgentRunCommand(
                testRuns.request("hi"), new IdempotencyKey("it-" + UUID.randomUUID()), Optional.empty());
        ExecutorService executor = Executors.newFixedThreadPool(2);
        try {
            Future<AgentRun> first = executor.submit(() -> saga.createAgentRun(command));
            assertThat(modelEntered.await(5, TimeUnit.SECONDS)).isTrue();
            List<Throwable> secondFailures = new ArrayList<>();
            try {
                executor.submit(() -> saga.createAgentRun(command)).get(5, TimeUnit.SECONDS);
            } catch (java.util.concurrent.ExecutionException e) {
                secondFailures.add(e.getCause());
            }
            release.countDown();

            assertThat(secondFailures).singleElement().isInstanceOf(IdempotencyRequestInProgressException.class);
            assertThat(first.get(5, TimeUnit.SECONDS).status()).isEqualTo(AgentRunStatus.COMPLETED);
            assertThat(saga.createAgentRun(command).id()).isEqualTo(first.get().id());
            assertThat(models.invocations).hasSize(1);
        } finally {
            release.countDown();
            executor.shutdownNow();
        }
    }

    private static void await(CountDownLatch latch) {
        try {
            latch.await(5, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
