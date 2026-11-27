package aiops.target.orchestrator.run.application;

import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunNotFoundException;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.PropagationContext;
import aiops.target.orchestrator.run.domain.QuotaClient;
import aiops.target.orchestrator.run.domain.ReservationId;
import java.time.Clock;
import java.time.temporal.ChronoUnit;
import java.util.Objects;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.transaction.support.TransactionOperations;

/** Agent Run 조회·취소. 취소: CANCELLED 저장(조건부 갱신) → 예약 해제(보상). 트랜잭션 안 원격 호출 없음. */
public class AgentRunService {

    private static final Logger log = LoggerFactory.getLogger(AgentRunService.class);

    static final String CANCEL_AGENT_RUN = "cancelAgentRun";

    /** 동시 전이(사가 진행) 충돌 시 재판정 최대 횟수. */
    private static final int MAX_ATTEMPTS = 3;

    private final AgentRunRepository runs;
    private final QuotaClient quota;
    private final TransactionOperations transactions;
    private final Clock clock;

    public AgentRunService(
            AgentRunRepository runs, QuotaClient quota, TransactionOperations transactions, Clock clock) {
        this.runs = Objects.requireNonNull(runs, "runs must not be null");
        this.quota = Objects.requireNonNull(quota, "quota must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
    }

    /** Run과 스텝 조회. 부재 시 {@link AgentRunNotFoundException}. */
    public AgentRun getAgentRun(AgentRunId id) {
        return runs.findById(id).orElseThrow(() -> new AgentRunNotFoundException(id));
    }

    /**
     * Run 취소. 이미 CANCELLED면 변경 없이 예약 해제만 재시도 (usage-service 해제는 멱등).
     *
     * @throws aiops.target.shared.kernel.IllegalStatusTransitionException 종료 상태·OUTCOME_UNKNOWN
     * @throws aiops.target.orchestrator.run.domain.DownstreamFailedException CANCELLED 저장 후 예약 해제 실패
     */
    public AgentRun cancelAgentRun(AgentRunId id, Optional<String> traceparent) {
        Objects.requireNonNull(traceparent, "traceparent must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            AgentRun run = getAgentRun(id);
            PropagationContext context = new PropagationContext(traceparent, run.workspaceId());
            if (run.status() == AgentRunStatus.CANCELLED) {
                run.reservationId().ifPresent(reservationId -> release(run, reservationId, context));
                return run;
            }
            AgentRunStatus from = run.status();
            run.cancel(clock.instant().truncatedTo(ChronoUnit.MICROS));
            if (Boolean.TRUE.equals(transactions.execute(status -> runs.update(run, from, CANCEL_AGENT_RUN)))) {
                EventLog.info(
                        log,
                        "agent_run_cancelled",
                        "run_id",
                        run.id(),
                        "workspace_id",
                        run.workspaceId(),
                        "from_status",
                        from,
                        "steps",
                        run.stepCount());
                run.reservationId().ifPresent(reservationId -> release(run, reservationId, context));
                return run;
            }
        }
        throw new IllegalStateException("agent run " + id + " cancel not resolved after " + MAX_ATTEMPTS + " attempts");
    }

    /** 정책 거절(이미 확정·만료된 예약 등)은 해제 대상 부재로 보고 로그만 기록. 시스템 장애는 호출 측 전달. */
    private void release(AgentRun run, ReservationId reservationId, PropagationContext context) {
        try {
            quota.releaseReservation(reservationId, context);
        } catch (DownstreamRejectedException e) {
            EventLog.warn(
                    log,
                    "quota_release_rejected",
                    "run_id",
                    run.id(),
                    "reservation_id",
                    reservationId,
                    "server.service.name",
                    e.downstream().serviceName(),
                    "error_code",
                    e.code());
        }
    }
}
