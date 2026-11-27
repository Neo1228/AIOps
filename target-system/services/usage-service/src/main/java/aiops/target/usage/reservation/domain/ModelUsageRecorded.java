package aiops.target.usage.reservation.domain;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.Instant;
import java.util.Objects;

/**
 * 모델 호출 1건의 실제 토큰 사용량 이벤트 (contracts/events/model-usage-recorded.v1.schema.json). 발행: llm-gateway.
 *
 * <p>소비 규칙: {@code eventId} 기준 멱등, 순서 보장 가정 금지 (design-conventions §5.3).
 */
public record ModelUsageRecorded(
        EventId eventId,
        Instant occurredAt,
        ModelInvocationId invocationId,
        AgentRunId runId,
        ReservationId reservationId,
        WorkspaceId workspaceId,
        TokenCount inputTokens,
        TokenCount outputTokens) {

    /** 계약의 {@code event_type} 값. */
    public static final String EVENT_TYPE = "ModelUsageRecorded";

    public ModelUsageRecorded {
        Objects.requireNonNull(eventId, "eventId must not be null");
        Objects.requireNonNull(occurredAt, "occurredAt must not be null");
        Objects.requireNonNull(invocationId, "invocationId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(reservationId, "reservationId must not be null");
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(inputTokens, "inputTokens must not be null");
        Objects.requireNonNull(outputTokens, "outputTokens must not be null");
    }

    /** 입력 + 출력 토큰. */
    public TokenCount totalTokens() {
        return inputTokens.plus(outputTokens);
    }
}
