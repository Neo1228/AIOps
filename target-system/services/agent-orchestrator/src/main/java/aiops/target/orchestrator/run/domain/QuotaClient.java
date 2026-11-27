package aiops.target.orchestrator.run.domain;

import java.time.Duration;

/**
 * usage-service 쿼터 예약 포트. 실패: {@link DownstreamRejectedException}(정책 거절), {@link DownstreamFailedException}(시스템
 * 장애).
 */
public interface QuotaClient {

    /**
     * 쿼터 예약 ({@code reserveQuota}). 같은 멱등 키 재요청은 같은 예약.
     *
     * @param timeout 이번 호출 상한 (설정 read timeout과 Run 남은 시간 중 작은 값 적용)
     */
    ReservationId reserveQuota(
            WorkspaceId workspaceId,
            AgentRunId runId,
            long requestedTokens,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout);

    /** 예약 확정 ({@code captureReservation}): Run 전체 모델 호출 토큰 합계. */
    void captureReservation(ReservationId reservationId, TokenUsage usage, PropagationContext context);

    /** 예약 해제 ({@code releaseReservation}, 보상). RELEASED 재요청은 성공. */
    void releaseReservation(ReservationId reservationId, PropagationContext context);
}
