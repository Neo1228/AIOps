package aiops.target.orchestrator.run.domain;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Objects;
import java.util.Optional;

/**
 * 에이전트 실행 1회 (오케스트레이션 사가의 상태 보유). 전이 규칙: {@link AgentRunStatus}.
 *
 * <p>전이마다 {@code version} 1 증가. 저장소는 {@code version - 1} 조건부 갱신으로 동시 전이(취소) 충돌 감지
 * (design-conventions §4). 스텝 추가는 IN_PROGRESS 자기 전이.
 */
public final class AgentRun {

    private static final String ENTITY = "AgentRun";

    private final AgentRunId id;
    private final WorkspaceId workspaceId;
    private final AgentId agentId;
    private final ConversationId conversationId;
    private final MessageId messageId;
    private final IdempotencyKey idempotencyKey;
    private final String requestFingerprint;
    private final List<AgentStep> steps;
    private final Instant createdAt;
    private AgentRunStatus status;
    private AgentRunIncompleteReason incompleteReason;
    private ErrorDetail error;
    private ReservationId reservationId;
    private String output;
    private Instant completedAt;
    private Instant updatedAt;
    private long version;

    private AgentRun(
            AgentRunId id,
            WorkspaceId workspaceId,
            AgentId agentId,
            ConversationId conversationId,
            MessageId messageId,
            IdempotencyKey idempotencyKey,
            String requestFingerprint,
            AgentRunStatus status,
            AgentRunIncompleteReason incompleteReason,
            ErrorDetail error,
            ReservationId reservationId,
            String output,
            List<AgentStep> steps,
            Instant createdAt,
            Instant completedAt,
            Instant updatedAt,
            long version) {
        this.id = Objects.requireNonNull(id, "id must not be null");
        this.workspaceId = Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        this.agentId = Objects.requireNonNull(agentId, "agentId must not be null");
        this.conversationId = Objects.requireNonNull(conversationId, "conversationId must not be null");
        this.messageId = Objects.requireNonNull(messageId, "messageId must not be null");
        this.idempotencyKey = Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        this.requestFingerprint = Objects.requireNonNull(requestFingerprint, "requestFingerprint must not be null");
        this.status = Objects.requireNonNull(status, "status must not be null");
        this.incompleteReason = incompleteReason;
        this.error = error;
        this.reservationId = reservationId;
        this.output = output;
        this.steps = new ArrayList<>(Objects.requireNonNull(steps, "steps must not be null"));
        this.createdAt = Objects.requireNonNull(createdAt, "createdAt must not be null");
        this.completedAt = completedAt;
        this.updatedAt = Objects.requireNonNull(updatedAt, "updatedAt must not be null");
        this.version = version;
    }

    /** Run 생성 (QUEUED, version 0). */
    public static AgentRun queue(AgentRunId id, AgentRunRequest request, IdempotencyKey idempotencyKey, Instant now) {
        Objects.requireNonNull(request, "request must not be null");
        return new AgentRun(
                id,
                request.workspaceId(),
                request.agentId(),
                request.conversationId(),
                request.messageId(),
                idempotencyKey,
                request.fingerprint(),
                AgentRunStatus.QUEUED,
                null,
                null,
                null,
                null,
                List.of(),
                now,
                null,
                now,
                0);
    }

    /** 저장소 복원. 상태 검사 없음. 스텝은 sequence 오름차순. */
    public static AgentRun restore(
            AgentRunId id,
            WorkspaceId workspaceId,
            AgentId agentId,
            ConversationId conversationId,
            MessageId messageId,
            IdempotencyKey idempotencyKey,
            String requestFingerprint,
            AgentRunStatus status,
            AgentRunIncompleteReason incompleteReason,
            ErrorDetail error,
            ReservationId reservationId,
            String output,
            List<AgentStep> steps,
            Instant createdAt,
            Instant completedAt,
            Instant updatedAt,
            long version) {
        return new AgentRun(
                id,
                workspaceId,
                agentId,
                conversationId,
                messageId,
                idempotencyKey,
                requestFingerprint,
                status,
                incompleteReason,
                error,
                reservationId,
                output,
                steps,
                createdAt,
                completedAt,
                updatedAt,
                version);
    }

    /** QUEUED → QUOTA_RESERVED. */
    public void reserveQuota(ReservationId reservationId, Instant now) {
        Objects.requireNonNull(reservationId, "reservationId must not be null");
        transitionTo(AgentRunStatus.QUOTA_RESERVED, now);
        this.reservationId = reservationId;
    }

    /** QUOTA_RESERVED → IN_PROGRESS. */
    public void start(Instant now) {
        transitionTo(AgentRunStatus.IN_PROGRESS, now);
    }

    /** IN_PROGRESS 자기 전이 + MODEL_CALL 스텝 추가. */
    public AgentStep startModelCall(AgentStepId stepId, Instant now) {
        requireStepAddable();
        transitionTo(AgentRunStatus.IN_PROGRESS, now);
        AgentStep step = AgentStep.startModelCall(stepId, id, steps.size() + 1, now);
        steps.add(step);
        return step;
    }

    /** IN_PROGRESS 자기 전이 + TOOL_CALL 스텝 추가. */
    public AgentStep startToolCall(AgentStepId stepId, String toolName, String toolCallId, Instant now) {
        requireStepAddable();
        transitionTo(AgentRunStatus.IN_PROGRESS, now);
        AgentStep step = AgentStep.startToolCall(stepId, id, steps.size() + 1, toolName, toolCallId, now);
        steps.add(step);
        return step;
    }

    /** IN_PROGRESS → COMPLETED. 최종 응답 기록. 확정(capture)은 저장 후 사가가 실행. */
    public void complete(String output, Instant now) {
        Objects.requireNonNull(output, "output must not be null");
        transitionTo(AgentRunStatus.COMPLETED, now);
        this.output = output;
    }

    /**
     * IN_PROGRESS → INCOMPLETE(MAX_STEPS_EXCEEDED). 한도 도달 종료, 보상은 실제 사용량 확정. 최종 응답 생성 호출(한도 초과분 MODEL_CALL 스텝, {@link
     * #startModelCall})이 성공했으면 그 응답을 {@code partialOutput}으로 기록, 호출하지 않았거나 실패했으면 null (출력 없음).
     */
    public void reachStepLimit(String partialOutput, Instant now) {
        markIncomplete(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED, partialOutput, now);
    }

    /** IN_PROGRESS → INCOMPLETE. 한도 도달 종료, 보상은 실제 사용량 확정. 출력 없음 (MAX_STEPS_EXCEEDED). */
    public void markIncomplete(AgentRunIncompleteReason reason, Instant now) {
        if (reason == AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED) {
            throw new IllegalArgumentException("OUTPUT_LIMIT_REACHED requires the truncated output");
        }
        markIncomplete(reason, null, now);
    }

    /** IN_PROGRESS → INCOMPLETE(OUTPUT_LIMIT_REACHED). 출력 토큰 한도 도달로 잘린 최종 응답 기록, 보상은 실제 사용량 확정. */
    public void reachOutputLimit(String truncatedOutput, Instant now) {
        Objects.requireNonNull(truncatedOutput, "truncatedOutput must not be null");
        markIncomplete(AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED, truncatedOutput, now);
    }

    private void markIncomplete(AgentRunIncompleteReason reason, String output, Instant now) {
        Objects.requireNonNull(reason, "reason must not be null");
        transitionTo(AgentRunStatus.INCOMPLETE, now);
        this.incompleteReason = reason;
        this.output = output;
    }

    /** → FAILED. 시스템 장애, 보상(쿼터 해제)은 저장 후 사가가 실행. */
    public void fail(ErrorDetail error, Instant now) {
        Objects.requireNonNull(error, "error must not be null");
        transitionTo(AgentRunStatus.FAILED, now);
        this.error = error;
    }

    /** QUEUED → REJECTED. 하위 정책 거절 (쿼터 부족, 워크스페이스 부재). */
    public void reject(ErrorDetail error, Instant now) {
        Objects.requireNonNull(error, "error must not be null");
        transitionTo(AgentRunStatus.REJECTED, now);
        this.error = error;
    }

    /** IN_PROGRESS → OUTCOME_UNKNOWN. 모델 호출 timeout·응답 유실, 쿼터 예약 유지 (대사 대상). */
    public void markOutcomeUnknown(ErrorDetail error, Instant now) {
        Objects.requireNonNull(error, "error must not be null");
        transitionTo(AgentRunStatus.OUTCOME_UNKNOWN, now);
        this.error = error;
    }

    /**
     * OUTCOME_UNKNOWN → FAILED({@link ErrorDetail#OUTCOME_UNRESOLVED}). 대사 기준 시간 경과로 실패 확정, 보상(쿼터 해제)은 저장 후
     * 실행. 대사는 OUTCOME_UNKNOWN Run만 대상: 다른 상태면 FAILED 전이 허용 여부와 무관하게 거부.
     */
    public void failUnresolvedOutcome(Instant now) {
        if (status != AgentRunStatus.OUTCOME_UNKNOWN) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, AgentRunStatus.FAILED);
        }
        transitionTo(AgentRunStatus.FAILED, now);
        this.error = new ErrorDetail(ErrorDetail.OUTCOME_UNRESOLVED, "agent run outcome unresolved");
    }

    /** QUEUED·QUOTA_RESERVED·IN_PROGRESS → CANCELLED. 보상(쿼터 해제)은 저장 후 실행. */
    public void cancel(Instant now) {
        transitionTo(AgentRunStatus.CANCELLED, now);
    }

    /** 모든 MODEL_CALL 스텝 토큰 합계. */
    public TokenUsage usage() {
        TokenUsage total = TokenUsage.ZERO;
        for (AgentStep step : steps) {
            total = total.plus(step.usage());
        }
        return total;
    }

    public int stepCount() {
        return steps.size();
    }

    private void requireStepAddable() {
        if (status != AgentRunStatus.IN_PROGRESS) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, AgentRunStatus.IN_PROGRESS);
        }
    }

    private void transitionTo(AgentRunStatus next, Instant now) {
        Objects.requireNonNull(now, "now must not be null");
        if (!status.canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, next);
        }
        status = next;
        updatedAt = now;
        version++;
        if (next.isTerminal()) {
            completedAt = now;
        }
    }

    public AgentRunId id() {
        return id;
    }

    public WorkspaceId workspaceId() {
        return workspaceId;
    }

    public AgentId agentId() {
        return agentId;
    }

    public ConversationId conversationId() {
        return conversationId;
    }

    public MessageId messageId() {
        return messageId;
    }

    public IdempotencyKey idempotencyKey() {
        return idempotencyKey;
    }

    /** 생성 요청 본문 지문 ({@link AgentRunRequest#fingerprint()}). */
    public String requestFingerprint() {
        return requestFingerprint;
    }

    public AgentRunStatus status() {
        return status;
    }

    public Optional<AgentRunIncompleteReason> incompleteReason() {
        return Optional.ofNullable(incompleteReason);
    }

    /** FAILED 최종 오류, REJECTED 거절 사유, OUTCOME_UNKNOWN 결과 불명 원인. */
    public Optional<ErrorDetail> error() {
        return Optional.ofNullable(error);
    }

    public Optional<ReservationId> reservationId() {
        return Optional.ofNullable(reservationId);
    }

    public Optional<String> output() {
        return Optional.ofNullable(output);
    }

    /** 스텝 목록 (sequence 오름차순, 읽기 전용). */
    public List<AgentStep> steps() {
        return Collections.unmodifiableList(steps);
    }

    public Instant createdAt() {
        return createdAt;
    }

    /** 종료 상태 도달 시각. */
    public Optional<Instant> completedAt() {
        return Optional.ofNullable(completedAt);
    }

    /** 마지막 전이 시각 (생성 시 생성 시각). */
    public Instant updatedAt() {
        return updatedAt;
    }

    /** 전이 횟수 기준 낙관적 잠금 버전. */
    public long version() {
        return version;
    }
}
