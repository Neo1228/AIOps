package aiops.target.orchestrator.run.domain;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;

/**
 * Agent Run 안의 단계 하나: 모델 호출(MODEL_CALL) 또는 툴 실행(TOOL_CALL).
 *
 * <p>상태: {@code IN_PROGRESS → COMPLETED | FAILED | TIMED_OUT}. 재시도 시 기존 스텝 불변, 새 스텝 생성.
 */
public final class AgentStep {

    private static final String ENTITY = "AgentStep";

    private final AgentStepId id;
    private final AgentRunId runId;
    private final int sequence;
    private final AgentStepKind kind;
    private final String toolName;
    private final String toolCallId;
    private final Instant startedAt;
    private AgentStepStatus status;
    private String model;
    private UUID invocationId;
    private TokenUsage usage;
    private ErrorDetail error;
    private Instant completedAt;

    private AgentStep(
            AgentStepId id,
            AgentRunId runId,
            int sequence,
            AgentStepKind kind,
            AgentStepStatus status,
            String model,
            String toolName,
            String toolCallId,
            UUID invocationId,
            TokenUsage usage,
            ErrorDetail error,
            Instant startedAt,
            Instant completedAt) {
        this.id = Objects.requireNonNull(id, "id must not be null");
        this.runId = Objects.requireNonNull(runId, "runId must not be null");
        if (sequence < 1) {
            throw new IllegalArgumentException("sequence must be >= 1: " + sequence);
        }
        this.sequence = sequence;
        this.kind = Objects.requireNonNull(kind, "kind must not be null");
        this.status = Objects.requireNonNull(status, "status must not be null");
        if (kind == AgentStepKind.TOOL_CALL && (toolName == null || toolCallId == null)) {
            throw new IllegalArgumentException("TOOL_CALL step requires toolName and toolCallId");
        }
        this.model = model;
        this.toolName = toolName;
        this.toolCallId = toolCallId;
        this.invocationId = invocationId;
        this.usage = Objects.requireNonNull(usage, "usage must not be null");
        this.error = error;
        this.startedAt = Objects.requireNonNull(startedAt, "startedAt must not be null");
        this.completedAt = completedAt;
    }

    /** MODEL_CALL 스텝 시작 (IN_PROGRESS). */
    static AgentStep startModelCall(AgentStepId id, AgentRunId runId, int sequence, Instant now) {
        return new AgentStep(
                id,
                runId,
                sequence,
                AgentStepKind.MODEL_CALL,
                AgentStepStatus.IN_PROGRESS,
                null,
                null,
                null,
                null,
                TokenUsage.ZERO,
                null,
                now,
                null);
    }

    /** TOOL_CALL 스텝 시작 (IN_PROGRESS). */
    static AgentStep startToolCall(
            AgentStepId id, AgentRunId runId, int sequence, String toolName, String toolCallId, Instant now) {
        return new AgentStep(
                id,
                runId,
                sequence,
                AgentStepKind.TOOL_CALL,
                AgentStepStatus.IN_PROGRESS,
                null,
                Objects.requireNonNull(toolName, "toolName must not be null"),
                Objects.requireNonNull(toolCallId, "toolCallId must not be null"),
                null,
                TokenUsage.ZERO,
                null,
                now,
                null);
    }

    /** 저장소 복원. 상태 검사 없음. */
    public static AgentStep restore(
            AgentStepId id,
            AgentRunId runId,
            int sequence,
            AgentStepKind kind,
            AgentStepStatus status,
            String model,
            String toolName,
            String toolCallId,
            UUID invocationId,
            TokenUsage usage,
            ErrorDetail error,
            Instant startedAt,
            Instant completedAt) {
        return new AgentStep(
                id,
                runId,
                sequence,
                kind,
                status,
                model,
                toolName,
                toolCallId,
                invocationId,
                usage,
                error,
                startedAt,
                completedAt);
    }

    /** 모델 호출 성공: 호출 ID, 응답 모델, 토큰 사용량 기록. */
    public void completeModelCall(UUID invocationId, String responseModel, TokenUsage usage, Instant now) {
        requireKind(AgentStepKind.MODEL_CALL);
        transitionTo(AgentStepStatus.COMPLETED, now);
        this.invocationId = Objects.requireNonNull(invocationId, "invocationId must not be null");
        this.model = Objects.requireNonNull(responseModel, "responseModel must not be null");
        this.usage = Objects.requireNonNull(usage, "usage must not be null");
    }

    /** 툴 실행 성공: 실행 ID 기록. */
    public void completeToolCall(UUID invocationId, Instant now) {
        requireKind(AgentStepKind.TOOL_CALL);
        transitionTo(AgentStepStatus.COMPLETED, now);
        this.invocationId = Objects.requireNonNull(invocationId, "invocationId must not be null");
    }

    /** 실패 (하위 오류 응답, 입력 거절, 허용 목록 밖 툴). */
    public void fail(ErrorDetail error, Instant now) {
        transitionTo(AgentStepStatus.FAILED, now);
        this.error = Objects.requireNonNull(error, "error must not be null");
    }

    /** 시간 초과 (결과 불명 포함). */
    public void timeOut(ErrorDetail error, Instant now) {
        transitionTo(AgentStepStatus.TIMED_OUT, now);
        this.error = Objects.requireNonNull(error, "error must not be null");
    }

    private void requireKind(AgentStepKind expected) {
        if (kind != expected) {
            throw new IllegalStateException("step " + id + " is " + kind + ", not " + expected);
        }
    }

    private void transitionTo(AgentStepStatus next, Instant now) {
        if (!status.canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, next);
        }
        status = next;
        completedAt = Objects.requireNonNull(now, "now must not be null");
    }

    public AgentStepId id() {
        return id;
    }

    public AgentRunId runId() {
        return runId;
    }

    public int sequence() {
        return sequence;
    }

    public AgentStepKind kind() {
        return kind;
    }

    public AgentStepStatus status() {
        return status;
    }

    /** MODEL_CALL 응답 모델 (업스트림 모델 이름). 완료 전·TOOL_CALL은 빈 값. */
    public Optional<String> model() {
        return Optional.ofNullable(model);
    }

    public Optional<String> toolName() {
        return Optional.ofNullable(toolName);
    }

    /** TOOL_CALL의 모델 응답 툴 호출 ID. */
    public Optional<String> toolCallId() {
        return Optional.ofNullable(toolCallId);
    }

    public Optional<UUID> invocationId() {
        return Optional.ofNullable(invocationId);
    }

    /** MODEL_CALL 토큰 사용량. 그 밖에는 0. */
    public TokenUsage usage() {
        return usage;
    }

    public Optional<ErrorDetail> error() {
        return Optional.ofNullable(error);
    }

    public Instant startedAt() {
        return startedAt;
    }

    public Optional<Instant> completedAt() {
        return Optional.ofNullable(completedAt);
    }
}
