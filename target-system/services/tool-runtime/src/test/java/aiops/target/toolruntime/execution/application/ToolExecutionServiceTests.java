package aiops.target.toolruntime.execution.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowableOfType;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import aiops.target.toolruntime.calculator.infrastructure.CalculatorTool;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.target.toolruntime.execution.domain.ToolExecutionQueueFullException;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.execution.domain.ToolExecutionStatus;
import aiops.target.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.target.toolruntime.execution.infrastructure.InMemoryIdempotencyStore;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.RecordingTool;
import aiops.target.toolruntime.tool.domain.ToolName;
import aiops.target.toolruntime.tool.domain.ToolNotFoundException;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class ToolExecutionServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration TIMEOUT = Duration.ofMillis(200);

    private final RecordingTool echo = RecordingTool.returning("echo", Map.of("answer", 42));
    private final RecordingTool slow = RecordingTool.delayed("slow", Duration.ofSeconds(10));
    private final RecordingTool broken = RecordingTool.failing("broken", new IllegalStateException("bug"));
    private final ExecutorService executor = Executors.newFixedThreadPool(2);
    private final ToolExecutionService service = new ToolExecutionService(
            new ToolRegistry(List.of(echo, slow, broken, new CalculatorTool()), TIMEOUT, Map.of()),
            new InMemoryIdempotencyStore(100, Duration.ofMinutes(10)),
            executor,
            Clock.fixed(NOW, ZoneOffset.UTC));

    @AfterEach
    void shutdown() {
        executor.shutdownNow();
    }

    private static ToolExecutionRequest request(String tool, Map<String, Object> arguments) {
        return new ToolExecutionRequest(UUID.randomUUID(), UUID.randomUUID(), "call_1", new ToolName(tool), arguments);
    }

    private static IdempotencyKey newKey() {
        return new IdempotencyKey(UUID.randomUUID().toString());
    }

    @Test
    void executesRegisteredToolAndRecordsCompletion() {
        ToolExecutionRequest request = request("echo", Map.of());

        ToolExecution execution = service.executeTool(newKey(), request);

        assertThat(execution.status()).isEqualTo(ToolExecutionStatus.COMPLETED);
        assertThat(execution.output()).isEqualTo(Map.of("answer", 42));
        assertThat(execution.runId()).isEqualTo(request.runId());
        assertThat(execution.toolCallId()).isEqualTo("call_1");
        assertThat(execution.startedAt()).isEqualTo(NOW);
        assertThat(execution.completedAt()).isEqualTo(NOW);
    }

    @Test
    void rejectsToolOutsideAllowlistWithoutExecuting() {
        IdempotencyKey key = newKey();

        assertThatThrownBy(() -> service.executeTool(key, request("shell", Map.of())))
                .isInstanceOf(ToolNotFoundException.class);
        assertThat(service.executeTool(key, request("echo", Map.of())).status())
                .isEqualTo(ToolExecutionStatus.COMPLETED);
    }

    @Test
    void rejectsArgumentsOutsideSchemaBeforeExecution() {
        assertThatThrownBy(() -> service.executeTool(newKey(), request("echo", Map.of("unknown", 1))))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.unknown: is not allowed");
        assertThat(echo.calls()).isZero();
    }

    @Test
    void propagatesInputErrorsDetectedByToolAndReleasesKey() {
        IdempotencyKey key = newKey();
        ToolExecutionRequest divisionByZero = request("calculator", Map.of("expression", "1/0"));

        assertThatThrownBy(() -> service.executeTool(key, divisionByZero))
                .isInstanceOf(InvalidToolInputException.class)
                .hasMessage("arguments.expression: divides by zero");
        assertThat(service.executeTool(key, request("calculator", Map.of("expression", "1/4")))
                        .output())
                .containsEntry("result", "0.25");
    }

    @Test
    void timesOutLongRunningToolAndInterruptsIt() throws Exception {
        long start = System.nanoTime();

        ToolExecutionTimeoutException timeout = catchThrowableOfType(
                ToolExecutionTimeoutException.class, () -> service.executeTool(newKey(), request("slow", Map.of())));

        assertThat(Duration.ofNanos(System.nanoTime() - start)).isLessThan(Duration.ofSeconds(5));
        assertThat(timeout.execution().status()).isEqualTo(ToolExecutionStatus.TIMED_OUT);
        assertThat(timeout.execution().output()).isEmpty();
        assertThat(timeout.execution().completedAt()).isEqualTo(NOW);
        assertThat(slow.awaitInterrupted(Duration.ofSeconds(5))).isTrue();
    }

    @Test
    void releasesKeyAfterTimeoutSoRetryExecutesAgain() {
        IdempotencyKey key = newKey();
        ToolExecutionRequest request = request("slow", Map.of());

        assertThatThrownBy(() -> service.executeTool(key, request)).isInstanceOf(ToolExecutionTimeoutException.class);
        assertThatThrownBy(() -> service.executeTool(key, request)).isInstanceOf(ToolExecutionTimeoutException.class);
        assertThat(slow.calls()).isEqualTo(2);
    }

    @Test
    void countsQueueWaitTowardsTimeout() throws Exception {
        ExecutorService single = Executors.newSingleThreadExecutor();
        try {
            RecordingTool blocker = RecordingTool.delayed("blocker", Duration.ofSeconds(10));
            ToolExecutionService singleThreaded = new ToolExecutionService(
                    new ToolRegistry(
                            List.of(blocker, echo), Duration.ofSeconds(5), Map.of(new ToolName("echo"), TIMEOUT)),
                    new InMemoryIdempotencyStore(10, Duration.ofMinutes(1)),
                    single,
                    Clock.fixed(NOW, ZoneOffset.UTC));
            CompletableFuture.runAsync(() -> singleThreaded.executeTool(newKey(), request("blocker", Map.of())));
            assertThat(blocker.awaitStarted(Duration.ofSeconds(5))).isTrue();

            assertThatThrownBy(() -> singleThreaded.executeTool(newKey(), request("echo", Map.of())))
                    .isInstanceOf(ToolExecutionTimeoutException.class);
            assertThat(echo.calls()).isZero();
        } finally {
            single.shutdownNow();
        }
    }

    @Test
    void reportsUnexpectedToolErrorAsFailure() {
        ToolExecutionFailedException failure = catchThrowableOfType(
                ToolExecutionFailedException.class, () -> service.executeTool(newKey(), request("broken", Map.of())));

        assertThat(failure.execution().status()).isEqualTo(ToolExecutionStatus.FAILED);
        assertThat(failure).hasRootCauseMessage("bug");
    }

    @Test
    void replaysCompletedExecutionForSameKeyAndRequest() {
        IdempotencyKey key = newKey();
        ToolExecutionRequest request = request("echo", Map.of("note", "hi"));

        ToolExecution first = service.executeTool(key, request);
        ToolExecution second = service.executeTool(key, request);

        assertThat(second).isEqualTo(first);
        assertThat(echo.calls()).isEqualTo(1);
    }

    @Test
    void rejectsSameKeyWithDifferentRequest() {
        IdempotencyKey key = newKey();
        ToolExecutionRequest request = request("echo", Map.of("note", "hi"));
        service.executeTool(key, request);

        ToolExecutionRequest changed = new ToolExecutionRequest(
                request.workspaceId(),
                request.runId(),
                request.toolCallId(),
                request.toolName(),
                Map.of("note", "bye"));

        assertThatThrownBy(() -> service.executeTool(key, changed)).isInstanceOf(IdempotencyKeyReusedException.class);
    }

    @Test
    void rejectsSameKeyWhileFirstRequestIsInProgress() throws Exception {
        IdempotencyKey key = newKey();
        ToolExecutionRequest request = request("slow", Map.of());
        CompletableFuture<?> first = CompletableFuture.runAsync(() -> service.executeTool(key, request));
        assertThat(slow.awaitStarted(Duration.ofSeconds(5))).isTrue();

        assertThatThrownBy(() -> service.executeTool(key, request))
                .isInstanceOf(IdempotencyRequestInProgressException.class);
        assertThatThrownBy(first::join).hasCauseInstanceOf(ToolExecutionTimeoutException.class);
    }

    @Test
    void rejectsWithoutExecutingWhenQueueIsFullAndReleasesKey() throws InterruptedException {
        CountDownLatch release = new CountDownLatch(1);
        ThreadPoolExecutor saturated = new ThreadPoolExecutor(
                1, 1, 0, TimeUnit.MILLISECONDS, new ArrayBlockingQueue<>(1), new ThreadPoolExecutor.AbortPolicy());
        try {
            saturated.execute(() -> awaitQuietly(release)); // 실행 스레드 점유
            saturated.execute(() -> awaitQuietly(release)); // 대기열 1칸 점유
            ToolExecutionService saturatedService = new ToolExecutionService(
                    new ToolRegistry(List.of(echo), TIMEOUT, Map.of()),
                    new InMemoryIdempotencyStore(100, Duration.ofMinutes(10)),
                    saturated,
                    Clock.fixed(NOW, ZoneOffset.UTC));
            IdempotencyKey key = newKey();
            ToolExecutionRequest request = request("echo", Map.of());

            assertThatThrownBy(() -> saturatedService.executeTool(key, request))
                    .isInstanceOf(ToolExecutionQueueFullException.class);
            // 키 해제: 같은 키 재요청도 처리 중(409) 대신 포화 거절
            assertThatThrownBy(() -> saturatedService.executeTool(key, request))
                    .isInstanceOf(ToolExecutionQueueFullException.class);
            assertThat(echo.calls()).isZero();
        } finally {
            release.countDown();
            saturated.shutdown();
            assertThat(saturated.awaitTermination(5, TimeUnit.SECONDS)).isTrue();
        }
    }

    private static void awaitQuietly(CountDownLatch latch) {
        try {
            latch.await();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
