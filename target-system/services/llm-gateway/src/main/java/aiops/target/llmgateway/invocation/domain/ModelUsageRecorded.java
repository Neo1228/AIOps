package aiops.target.llmgateway.invocation.domain;

import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

/**
 * 이벤트: 모델 호출 1건의 실제 토큰 사용량. 계약 contracts/events/model-usage-recorded.v1.schema.json.
 *
 * @param eventId 이벤트 식별자. 소비자의 멱등 처리 기준
 * @param occurredAt 모델 호출 완료 시각
 * @param invocationId 모델 호출 식별자
 * @param runId Agent Run 식별자
 * @param reservationId 쿼터 예약 식별자
 * @param workspaceId 워크스페이스 식별자
 * @param requestModel 요청 모델 별칭
 * @param responseModel 실제 업스트림 모델 이름 (제공자 응답 헤더 {@code X-Upstream-Model}, 부재 시 요청 모델 별칭)
 * @param usage 토큰 사용량
 */
public record ModelUsageRecorded(
        UUID eventId,
        Instant occurredAt,
        ModelInvocationId invocationId,
        AgentRunId runId,
        ReservationId reservationId,
        WorkspaceId workspaceId,
        ModelAlias requestModel,
        String responseModel,
        TokenUsage usage) {

    public static final String EVENT_TYPE = "ModelUsageRecorded";
    public static final int SCHEMA_VERSION = 1;
    public static final String PRODUCER = "llm-gateway";

    public ModelUsageRecorded {
        Objects.requireNonNull(eventId, "eventId must not be null");
        Objects.requireNonNull(occurredAt, "occurredAt must not be null");
        Objects.requireNonNull(invocationId, "invocationId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(reservationId, "reservationId must not be null");
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(requestModel, "requestModel must not be null");
        Objects.requireNonNull(responseModel, "responseModel must not be null");
        Objects.requireNonNull(usage, "usage must not be null");
    }

    /** 완료된 호출의 사용량 이벤트. occurredAt = 호출 완료 시각. */
    public static ModelUsageRecorded of(
            UUID eventId, ModelInvocation invocation, ReservationId reservationId, WorkspaceId workspaceId) {
        return new ModelUsageRecorded(
                eventId,
                invocation.completedAt(),
                invocation.id(),
                invocation.runId(),
                reservationId,
                workspaceId,
                invocation.requestModel(),
                invocation.completion().responseModel(),
                invocation.completion().usage());
    }
}
