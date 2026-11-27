package aiops.target.toolruntime.execution.domain;

import aiops.target.toolruntime.tool.domain.ToolName;
import java.time.Instant;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

/**
 * 툴 실행 시도 하나. Phase 0은 저장 없이 응답·로그로만 기록 (target-system.md §5).
 *
 * @param invocationId 실행 식별자 (계약 {@code invocation_id})
 * @param output 툴 결과. COMPLETED 외 상태는 빈 객체
 * @param completedAt 종료 시각. IN_PROGRESS 동안 null
 */
public record ToolExecution(
        UUID invocationId,
        UUID workspaceId,
        UUID runId,
        String toolCallId,
        ToolName toolName,
        ToolExecutionStatus status,
        Map<String, Object> output,
        Instant startedAt,
        Instant completedAt) {

    public ToolExecution {
        Objects.requireNonNull(invocationId, "invocationId must not be null");
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(toolCallId, "toolCallId must not be null");
        Objects.requireNonNull(toolName, "toolName must not be null");
        Objects.requireNonNull(status, "status must not be null");
        Objects.requireNonNull(startedAt, "startedAt must not be null");
        if (status.isTerminal() == (completedAt == null)) {
            throw new IllegalArgumentException("completedAt must be set exactly for terminal status");
        }
        output = Collections.unmodifiableMap(new LinkedHashMap<>(output));
    }

    /** 실행 시작 (IN_PROGRESS). */
    public static ToolExecution start(UUID invocationId, ToolExecutionRequest request, Instant startedAt) {
        return new ToolExecution(
                invocationId,
                request.workspaceId(),
                request.runId(),
                request.toolCallId(),
                request.toolName(),
                ToolExecutionStatus.IN_PROGRESS,
                Map.of(),
                startedAt,
                null);
    }

    public ToolExecution complete(Map<String, Object> result, Instant at) {
        return finish(ToolExecutionStatus.COMPLETED, result, at);
    }

    public ToolExecution fail(Instant at) {
        return finish(ToolExecutionStatus.FAILED, Map.of(), at);
    }

    public ToolExecution timeOut(Instant at) {
        return finish(ToolExecutionStatus.TIMED_OUT, Map.of(), at);
    }

    private ToolExecution finish(ToolExecutionStatus next, Map<String, Object> result, Instant at) {
        Objects.requireNonNull(at, "at must not be null");
        return new ToolExecution(
                invocationId,
                workspaceId,
                runId,
                toolCallId,
                toolName,
                status.requireTransitionTo(next),
                result,
                startedAt,
                at);
    }
}
