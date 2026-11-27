package aiops.target.orchestrator.run.infrastructure;

import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.TokenUsage;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

/** 테스트 대역 쿼터 클라이언트: 호출 기록, 예약 ID 생성, 지정 예외 발생, 예약 직전 부수 동작(동시 취소 재현). */
public final class RecordingQuotaClient implements QuotaClient {

    /** 예약 요청 기록. */
    public record Reservation(
            ReservationId reservationId,
            WorkspaceId workspaceId,
            AgentRunId runId,
            long requestedTokens,
            String idempotencyKey,
            Duration timeout) {}

    public final List<Reservation> reservations = new CopyOnWriteArrayList<>();
    public final Map<ReservationId, TokenUsage> captured = new ConcurrentHashMap<>();
    public final List<ReservationId> released = new CopyOnWriteArrayList<>();
    public final List<PropagationContext> contexts = new CopyOnWriteArrayList<>();

    private volatile RuntimeException reserveFailure;
    private volatile RuntimeException captureFailure;
    private volatile RuntimeException releaseFailure;
    private volatile Runnable beforeReserveReturns = () -> {};

    public void failReserve(RuntimeException failure) {
        this.reserveFailure = failure;
    }

    public void failCapture(RuntimeException failure) {
        this.captureFailure = failure;
    }

    public void failRelease(RuntimeException failure) {
        this.releaseFailure = failure;
    }

    /** 예약 성공 응답 직전 실행할 동작. */
    public void beforeReserveReturns(Runnable action) {
        this.beforeReserveReturns = action;
    }

    @Override
    public ReservationId reserveQuota(
            WorkspaceId workspaceId,
            AgentRunId runId,
            long requestedTokens,
            String idempotencyKey,
            PropagationContext context,
            Duration timeout) {
        contexts.add(context);
        if (reserveFailure != null) {
            throw reserveFailure;
        }
        ReservationId id = new ReservationId(UUID.randomUUID());
        reservations.add(new Reservation(id, workspaceId, runId, requestedTokens, idempotencyKey, timeout));
        beforeReserveReturns.run();
        return id;
    }

    @Override
    public void captureReservation(ReservationId reservationId, TokenUsage usage, PropagationContext context) {
        if (captureFailure != null) {
            throw captureFailure;
        }
        captured.put(reservationId, usage);
    }

    @Override
    public void releaseReservation(ReservationId reservationId, PropagationContext context) {
        if (releaseFailure != null) {
            throw releaseFailure;
        }
        released.add(reservationId);
    }
}
