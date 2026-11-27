package aiops.target.orchestrator.run.application;

import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.support.TransactionOperations;

/**
 * 결과 미확인(OUTCOME_UNKNOWN) Run 대사(reconciliation). Phase 0 규칙: 진입({@code updated_at}) 후 {@code after} 경과 → FAILED(
 * {@link ErrorDetail#OUTCOME_UNRESOLVED}) 저장(조건부 갱신) → 예약 해제(보상). 모델 호출 결과 조회 API 부재로 실패 확정 (조회 대사는
 * 후속).
 *
 * <p>트랜잭션 안 원격 호출 없음. 조건부 갱신 충돌(다른 인스턴스 선점)은 건너뜀. 해제 실패 시 예약은 usage-service 만료 처리에 위임.
 */
public class AgentRunReconciliation {

    private static final Logger log = LoggerFactory.getLogger(AgentRunReconciliation.class);

    private final AgentRunRepository runs;
    private final QuotaClient quota;
    private final TransactionOperations transactions;
    private final Clock clock;
    private final Duration after;

    public AgentRunReconciliation(
            AgentRunRepository runs,
            QuotaClient quota,
            TransactionOperations transactions,
            Clock clock,
            Duration after) {
        this.runs = Objects.requireNonNull(runs, "runs must not be null");
        this.quota = Objects.requireNonNull(quota, "quota must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.after = Objects.requireNonNull(after, "after must not be null");
    }

    /**
     * 기준 시간 경과 OUTCOME_UNKNOWN Run 최대 {@code limit}건 실패 확정.
     *
     * @return 이번 호출로 FAILED 확정된 Run (충돌·상태 변경 건 제외)
     */
    public List<AgentRun> reconcileOutcomeUnknownRuns(int limit) {
        if (limit <= 0) {
            throw new IllegalArgumentException("limit must be positive: " + limit);
        }
        Instant cutoff = clock.instant().minus(after);
        List<AgentRun> failed = new ArrayList<>();
        for (AgentRunId id : runs.listOutcomeUnknownRunIds(cutoff, limit)) {
            reconcile(id).ifPresent(failed::add);
        }
        return failed;
    }

    private Optional<AgentRun> reconcile(AgentRunId id) {
        Optional<AgentRun> found = runs.findById(id);
        if (found.isEmpty() || found.get().status() != AgentRunStatus.OUTCOME_UNKNOWN) {
            return Optional.empty();
        }
        AgentRun run = found.get();
        run.failUnresolvedOutcome(clock.instant());
        if (!save(run)) {
            return Optional.empty();
        }
        EventLog.info(
                log,
                "agent_run_outcome_unresolved",
                "run_id",
                run.id(),
                "workspace_id",
                run.workspaceId(),
                "from_status",
                AgentRunStatus.OUTCOME_UNKNOWN,
                "error_code",
                ErrorDetail.OUTCOME_UNRESOLVED,
                "reservation_id",
                run.reservationId().map(ReservationId::toString).orElse(null));
        run.reservationId().ifPresent(reservationId -> release(run, reservationId));
        return Optional.of(run);
    }

    private boolean save(AgentRun run) {
        return Boolean.TRUE.equals(transactions.execute(
                status -> runs.update(run, AgentRunStatus.OUTCOME_UNKNOWN, ErrorDetail.OUTCOME_UNRESOLVED)));
    }

    private void release(AgentRun run, ReservationId reservationId) {
        try {
            quota.releaseReservation(reservationId, new PropagationContext(Optional.empty(), run.workspaceId()));
        } catch (DownstreamFailedException e) {
            logReleaseFailure(
                    "quota_release_failed",
                    run,
                    reservationId,
                    e.toErrorDetail().code(),
                    e);
        } catch (DownstreamRejectedException e) {
            logReleaseFailure("quota_release_rejected", run, reservationId, e.code(), e);
        }
    }

    private static void logReleaseFailure(
            String event, AgentRun run, ReservationId reservationId, String code, RuntimeException e) {
        EventLog.warn(
                log,
                event,
                "run_id",
                run.id(),
                "reservation_id",
                reservationId,
                "server.service.name",
                "usage-service",
                "error_code",
                code,
                "detail",
                e.getMessage());
    }
}
