package aiops.target.toolruntime.execution.application;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import aiops.target.toolruntime.execution.domain.IdempotencyRecord;
import aiops.target.toolruntime.execution.domain.IdempotencyStore;
import aiops.target.toolruntime.execution.domain.ToolExecution;
import aiops.target.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.target.toolruntime.execution.domain.ToolExecutionQueueFullException;
import aiops.target.toolruntime.execution.domain.ToolExecutionRequest;
import aiops.target.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.RegisteredTool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.time.Clock;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.event.Level;
import org.slf4j.spi.LoggingEventBuilder;

/**
 * 툴 실행 유스케이스.
 *
 * <p>순서: 허용 목록 조회({@code 404}) → 입력 스키마 검증({@code 422}) → 멱등 키 선점 → 실행 스레드 풀에서 툴 실행, 툴별 timeout
 * 대기 → 결과 기록. 정책 거절은 키 선점 전 판정 (멱등 기록 미생성).
 *
 * <p>timeout: 제출 시점부터 대기 시간 측정(풀 대기 포함). 초과 시 실행 스레드 인터럽트, 상태 TIMED_OUT, 키 해제.
 *
 * <p>대기열 포화: 실행 스레드·유한 대기열 모두 사용 중이면 제출 거절, 실행 미시작({@code 503 UPSTREAM_UNAVAILABLE}), 키 해제.
 */
public final class ToolExecutionService {

    private static final Logger log = LoggerFactory.getLogger(ToolExecutionService.class);

    private final ToolRegistry registry;
    private final IdempotencyStore idempotencyStore;
    private final ExecutorService executor;
    private final Clock clock;

    public ToolExecutionService(
            ToolRegistry registry, IdempotencyStore idempotencyStore, ExecutorService executor, Clock clock) {
        this.registry = Objects.requireNonNull(registry, "registry must not be null");
        this.idempotencyStore = Objects.requireNonNull(idempotencyStore, "idempotencyStore must not be null");
        this.executor = Objects.requireNonNull(executor, "executor must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /**
     * 툴 실행. 같은 키·같은 요청의 재요청은 저장된 COMPLETED 결과 반환.
     *
     * @return COMPLETED 실행 기록
     * @throws aiops.target.toolruntime.tool.domain.ToolNotFoundException 허용 목록 밖 툴
     * @throws InvalidToolInputException 입력 스키마 불일치·입력 의미 오류
     * @throws IdempotencyKeyReusedException 같은 키, 다른 요청
     * @throws IdempotencyRequestInProgressException 같은 키 첫 요청 처리 중
     * @throws ToolExecutionTimeoutException 툴별 timeout 초과
     * @throws ToolExecutionQueueFullException 실행 대기열 포화로 실행 미시작
     * @throws ToolExecutionFailedException 툴 내부 오류
     */
    public ToolExecution executeTool(IdempotencyKey key, ToolExecutionRequest request) {
        RegisteredTool tool = registry.getTool(request.toolName());
        ToolArguments arguments = tool.definition().inputSchema().validate(request.arguments());

        Optional<IdempotencyRecord> existing = idempotencyStore.claim(key, request, clock.instant());
        if (existing.isPresent()) {
            return replay(key, request, existing.get());
        }
        try {
            ToolExecution completed =
                    run(tool, arguments, ToolExecution.start(UUID.randomUUID(), request, clock.instant()));
            idempotencyStore.complete(key, request, completed, clock.instant());
            return completed;
        } catch (RuntimeException e) {
            idempotencyStore.release(key);
            throw e;
        }
    }

    private static ToolExecution replay(IdempotencyKey key, ToolExecutionRequest request, IdempotencyRecord record) {
        if (!record.request().equals(request)) {
            throw new IdempotencyKeyReusedException(key);
        }
        return record.completedExecution().orElseThrow(() -> new IdempotencyRequestInProgressException(key));
    }

    private ToolExecution run(RegisteredTool tool, ToolArguments arguments, ToolExecution started) {
        long startNanos = System.nanoTime();
        Future<Map<String, Object>> future;
        try {
            future = executor.submit(() -> tool.tool().execute(arguments));
        } catch (RejectedExecutionException e) {
            logEvent(Level.WARN, "tool_execution_queue_full", started, startNanos, "UPSTREAM_UNAVAILABLE", e);
            throw new ToolExecutionQueueFullException(started, e);
        }
        try {
            Map<String, Object> output = future.get(tool.definition().timeout().toMillis(), TimeUnit.MILLISECONDS);
            ToolExecution completed = started.complete(output, clock.instant());
            logEvent(Level.INFO, "tool_execution_completed", completed, startNanos, null);
            return completed;
        } catch (TimeoutException e) {
            future.cancel(true);
            ToolExecution timedOut = started.timeOut(clock.instant());
            logEvent(Level.WARN, "tool_execution_timed_out", timedOut, startNanos, "TOOL_EXECUTION_TIMEOUT");
            throw new ToolExecutionTimeoutException(timedOut);
        } catch (ExecutionException e) {
            if (e.getCause() instanceof InvalidToolInputException invalid) {
                logEvent(Level.INFO, "tool_execution_rejected", started, startNanos, "INVALID_TOOL_INPUT");
                throw invalid;
            }
            throw failed(started, e.getCause(), startNanos);
        } catch (InterruptedException e) {
            future.cancel(true);
            Thread.currentThread().interrupt();
            throw failed(started, e, startNanos);
        }
    }

    private ToolExecutionFailedException failed(ToolExecution started, Throwable cause, long startNanos) {
        ToolExecution failed = started.fail(clock.instant());
        logEvent(Level.WARN, "tool_execution_failed", failed, startNanos, "TOOL_EXECUTION_FAILED", cause);
        return new ToolExecutionFailedException(failed, cause);
    }

    private static void logEvent(
            Level level, String event, ToolExecution execution, long startNanos, String errorCode) {
        logEvent(level, event, execution, startNanos, errorCode, null);
    }

    /**
     * 사건 로그 (design-conventions §7.4 {@code event} 키). 키-값은 SLF4J key-value와 메시지 양쪽에 기록: JSON 구조화 출력 전환(P0-11)
     * 전까지 평문 로그에서도 조회 가능. 툴 입력·결과 본문은 미기록.
     */
    private static void logEvent(
            Level level, String event, ToolExecution execution, long startNanos, String errorCode, Throwable cause) {
        Object[] keyValues = {
            "invocation_id", execution.invocationId(),
            "workspace_id", execution.workspaceId(),
            "run_id", execution.runId(),
            "tool_call_id", execution.toolCallId(),
            "tool_name", execution.toolName(),
            "status", execution.status(),
            "duration_ms", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startNanos),
            "error_code", errorCode
        };
        LoggingEventBuilder builder = log.atLevel(level).addKeyValue("event", event);
        StringBuilder message = new StringBuilder(event);
        for (int i = 0; i + 1 < keyValues.length; i += 2) {
            if (keyValues[i + 1] == null) {
                continue;
            }
            builder = builder.addKeyValue((String) keyValues[i], keyValues[i + 1]);
            message.append(' ').append(keyValues[i]).append('=').append(keyValues[i + 1]);
        }
        if (cause != null) {
            builder = builder.setCause(cause);
        }
        builder.log(message.toString());
    }
}
