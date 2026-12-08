package aiops.target.toolruntime.execution.application;

import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import aiops.target.toolruntime.execution.domain.BatchToolCall;
import aiops.target.toolruntime.execution.domain.BatchToolExecutionOutcome;
import aiops.target.toolruntime.execution.domain.BatchToolExecutionStatus;
import aiops.target.toolruntime.execution.domain.InvalidBatchRequestException;
import aiops.target.toolruntime.execution.domain.ToolExecutionFailedException;
import aiops.target.toolruntime.execution.domain.ToolExecutionQueueFullException;
import aiops.target.toolruntime.execution.domain.ToolExecutionTimeoutException;
import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import aiops.target.toolruntime.tool.domain.ToolNotFoundException;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * 여러 툴 호출을 병렬 실행하고 호출별 결과를 반환한다.
 *
 * <p>호출별 멱등 키를 사용하므로 재요청 시 이미 완료된 호출은 같은 결과를 재사용한다. 일괄 요청 자체의 멱등 키는 없어 일부 호출만
 * 재실행될 수 있다. 병렬도는 {@code batchExecutor} 크기로 제한한다.
 */
public final class BatchToolExecutionService {

    private static final Logger log = LoggerFactory.getLogger(BatchToolExecutionService.class);
    private static final int MAX_CALLS = 16;

    private final ToolExecutionService toolExecutionService;
    private final ExecutorService batchExecutor;

    public BatchToolExecutionService(ToolExecutionService toolExecutionService, ExecutorService batchExecutor) {
        this.toolExecutionService =
                Objects.requireNonNull(toolExecutionService, "toolExecutionService must not be null");
        this.batchExecutor = Objects.requireNonNull(batchExecutor, "batchExecutor must not be null");
    }

    /**
     * 요청 순서를 보존한 결과 목록. 실행 전 오류는 {@code REJECTED}, 실행 오류·timeout은 각 상태로 반환한다.
     *
     * @throws InvalidBatchRequestException 빈 목록·중복 tool_call_id
     */
    public List<BatchToolExecutionOutcome> execute(List<BatchToolCall> calls) {
        if (calls == null || calls.isEmpty()) {
            throw new InvalidBatchRequestException("calls must not be empty");
        }
        if (calls.size() > MAX_CALLS) {
            throw new InvalidBatchRequestException("calls must contain at most " + MAX_CALLS + " items");
        }
        Set<String> callIds = new HashSet<>();
        for (BatchToolCall call : calls) {
            if (!callIds.add(call.request().toolCallId())) {
                throw new InvalidBatchRequestException(
                        "tool_call_id must be unique: " + call.request().toolCallId());
            }
        }
        List<Callable<BatchToolExecutionOutcome>> tasks = calls.stream()
                .<Callable<BatchToolExecutionOutcome>>map(call -> () -> executeOne(call))
                .toList();
        try {
            List<Future<BatchToolExecutionOutcome>> futures = batchExecutor.invokeAll(tasks);
            List<BatchToolExecutionOutcome> items = new ArrayList<>(futures.size());
            for (int index = 0; index < futures.size(); index++) {
                try {
                    items.add(futures.get(index).get());
                } catch (ExecutionException e) {
                    BatchToolCall call = calls.get(index);
                    log.warn(
                            "batch item failed unexpectedly tool={} call={}",
                            call.request().toolName(),
                            call.request().toolCallId(),
                            e);
                    items.add(new BatchToolExecutionOutcome(
                            call.request().toolCallId(),
                            call.request().toolName(),
                            BatchToolExecutionStatus.FAILED,
                            null,
                            "TOOL_EXECUTION_FAILED",
                            "tool execution failed"));
                }
            }
            return items;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("batch execution interrupted", e);
        }
    }

    private BatchToolExecutionOutcome executeOne(BatchToolCall call) {
        try {
            var execution = toolExecutionService.executeTool(call.idempotencyKey(), call.request());
            return new BatchToolExecutionOutcome(
                    call.request().toolCallId(),
                    call.request().toolName(),
                    BatchToolExecutionStatus.COMPLETED,
                    execution,
                    null,
                    null);
        } catch (ToolNotFoundException e) {
            return rejected(call, "TOOL_NOT_FOUND", "tool is not registered");
        } catch (InvalidToolInputException e) {
            return rejected(call, "INVALID_TOOL_INPUT", e.getMessage());
        } catch (IdempotencyKeyReusedException e) {
            return rejected(call, "IDEMPOTENCY_KEY_REUSED", "idempotency key already used with a different request");
        } catch (IdempotencyRequestInProgressException e) {
            return rejected(
                    call, "IDEMPOTENCY_REQUEST_IN_PROGRESS", "request with the same idempotency key is in progress");
        } catch (ToolExecutionTimeoutException e) {
            return new BatchToolExecutionOutcome(
                    call.request().toolCallId(),
                    call.request().toolName(),
                    BatchToolExecutionStatus.TIMED_OUT,
                    e.execution(),
                    "TOOL_EXECUTION_TIMEOUT",
                    "tool execution timed out");
        } catch (ToolExecutionFailedException e) {
            return new BatchToolExecutionOutcome(
                    call.request().toolCallId(),
                    call.request().toolName(),
                    BatchToolExecutionStatus.FAILED,
                    e.execution(),
                    "TOOL_EXECUTION_FAILED",
                    "tool execution failed");
        } catch (ToolExecutionQueueFullException e) {
            return new BatchToolExecutionOutcome(
                    call.request().toolCallId(),
                    call.request().toolName(),
                    BatchToolExecutionStatus.FAILED,
                    e.execution(),
                    "UPSTREAM_UNAVAILABLE",
                    "tool execution queue is full");
        } catch (RuntimeException e) {
            log.warn(
                    "batch item failed tool={} call={}",
                    call.request().toolName(),
                    call.request().toolCallId(),
                    e);
            return new BatchToolExecutionOutcome(
                    call.request().toolCallId(),
                    call.request().toolName(),
                    BatchToolExecutionStatus.FAILED,
                    null,
                    "TOOL_EXECUTION_FAILED",
                    "tool execution failed");
        }
    }

    private static BatchToolExecutionOutcome rejected(BatchToolCall call, String code, String detail) {
        return new BatchToolExecutionOutcome(
                call.request().toolCallId(),
                call.request().toolName(),
                BatchToolExecutionStatus.REJECTED,
                null,
                code,
                detail);
    }
}
