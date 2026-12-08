package aiops.target.toolruntime.execution.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.toolruntime.calculator.infrastructure.CalculatorTool;
import aiops.target.toolruntime.execution.domain.BatchToolCall;
import aiops.target.toolruntime.execution.domain.BatchToolExecutionOutcome;
import aiops.target.toolruntime.execution.domain.BatchToolExecutionStatus;
import aiops.target.toolruntime.execution.domain.InvalidBatchRequestException;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.execution.infrastructure.InMemoryIdempotencyStore;
import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.RecordingTool;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class BatchToolExecutionServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    private final BarrierTool barrier = new BarrierTool();
    private final RecordingTool slow = RecordingTool.delayed("slow", Duration.ofSeconds(10));
    private final ExecutorService toolExecutor = Executors.newFixedThreadPool(4);
    private final ExecutorService batchExecutor = Executors.newFixedThreadPool(2);
    private final ToolExecutionService single = new ToolExecutionService(
            new ToolRegistry(
                    List.of(barrier, slow, new CalculatorTool()),
                    Duration.ofMillis(200),
                    Map.of(new ToolName("barrier"), Duration.ofSeconds(2))),
            new InMemoryIdempotencyStore(100, Duration.ofMinutes(10)),
            toolExecutor,
            Clock.fixed(NOW, ZoneOffset.UTC));
    private final BatchToolExecutionService service = new BatchToolExecutionService(single, batchExecutor);

    @AfterEach
    void shutdown() {
        batchExecutor.shutdownNow();
        toolExecutor.shutdownNow();
    }

    @Test
    void executesIndependentCallsConcurrentlyAndKeepsOrder() throws Exception {
        List<BatchToolCall> calls = List.of(call("c1", "barrier"), call("c2", "barrier"));

        CompletableFuture<List<BatchToolExecutionOutcome>> running =
                CompletableFuture.supplyAsync(() -> service.execute(calls));
        assertThat(barrier.awaitBothStarted(Duration.ofSeconds(2))).isTrue();
        barrier.release();

        List<BatchToolExecutionOutcome> items = running.get(2, TimeUnit.SECONDS);

        assertThat(items).extracting(BatchToolExecutionOutcome::toolCallId).containsExactly("c1", "c2");
        assertThat(items)
                .extracting(BatchToolExecutionOutcome::status)
                .containsOnly(BatchToolExecutionStatus.COMPLETED);
    }

    @Test
    void returnsRejectedItemForUnknownAndInvalidInput() {
        List<BatchToolExecutionOutcome> result = service.execute(List.of(
                call("missing", "not_registered"),
                new BatchToolCall(
                        new IdempotencyKey("invalid-key"),
                        new ToolExecutionRequest(
                                UUID.randomUUID(),
                                UUID.randomUUID(),
                                "invalid",
                                new ToolName("calculator"),
                                Map.of("expression", 1)))));

        assertThat(result).hasSize(2);
        assertThat(result.get(0).status()).isEqualTo(BatchToolExecutionStatus.REJECTED);
        assertThat(result.get(0).errorCode()).isEqualTo("TOOL_NOT_FOUND");
        assertThat(result.get(1).status()).isEqualTo(BatchToolExecutionStatus.REJECTED);
        assertThat(result.get(1).errorCode()).isEqualTo("INVALID_TOOL_INPUT");
    }

    @Test
    void returnsTimedOutItemWithoutFailingBatch() {
        List<BatchToolExecutionOutcome> result = service.execute(List.of(call("slow", "slow")));

        assertThat(result.getFirst().status()).isEqualTo(BatchToolExecutionStatus.TIMED_OUT);
        assertThat(result.getFirst().errorCode()).isEqualTo("TOOL_EXECUTION_TIMEOUT");
        assertThat(result.getFirst().execution()).isNotNull();
    }

    @Test
    void rejectsDuplicateToolCallIdsBeforeExecution() {
        assertThatThrownBy(() -> service.execute(List.of(call("same", "barrier"), call("same", "barrier"))))
                .isInstanceOf(InvalidBatchRequestException.class)
                .hasMessageContaining("unique");
    }

    @Test
    void rejectsMoreThanSixteenCalls() {
        List<BatchToolCall> calls = java.util.stream.IntStream.range(0, 17)
                .mapToObj(index -> call("c" + index, "barrier"))
                .toList();

        assertThatThrownBy(() -> service.execute(calls))
                .isInstanceOf(InvalidBatchRequestException.class)
                .hasMessageContaining("at most 16");
    }

    private static BatchToolCall call(String callId, String toolName) {
        return new BatchToolCall(
                new IdempotencyKey(UUID.randomUUID().toString()),
                new ToolExecutionRequest(
                        UUID.randomUUID(), UUID.randomUUID(), callId, new ToolName(toolName), Map.of("note", "x")));
    }

    private static final class BarrierTool implements Tool {
        private final CountDownLatch started = new CountDownLatch(2);
        private final CountDownLatch release = new CountDownLatch(1);

        @Override
        public ToolName name() {
            return new ToolName("barrier");
        }

        @Override
        public String description() {
            return "waits until two calls start";
        }

        @Override
        public InputSchema inputSchema() {
            return InputSchema.of(InputProperty.optionalString("note", "note", 0, 16, null));
        }

        @Override
        public Map<String, Object> execute(ToolArguments arguments) {
            started.countDown();
            try {
                if (!release.await(2, TimeUnit.SECONDS)) {
                    throw new IllegalStateException("release timeout");
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("interrupted", e);
            }
            return Map.of("ok", true);
        }

        boolean awaitBothStarted(Duration timeout) throws InterruptedException {
            return started.await(timeout.toMillis(), TimeUnit.MILLISECONDS);
        }

        void release() {
            release.countDown();
        }
    }
}
