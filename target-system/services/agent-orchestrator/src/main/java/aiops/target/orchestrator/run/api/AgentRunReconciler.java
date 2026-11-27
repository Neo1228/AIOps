package aiops.target.orchestrator.run.api;

import aiops.target.orchestrator.run.application.AgentRunReconciliation;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * 결과 미확인 Run 대사(reconciliation) 주기 실행 (인바운드 스케줄 어댑터). 주기 등록: {@code config} 패키지.
 *
 * <p>지표: 대사로 FAILED 확정된 Run 수 {@code aiops.agent.runs.unresolved}. 실행 1회 실패는 로그만 기록 (다음 주기 재시도).
 */
public final class AgentRunReconciler {

    static final String UNRESOLVED = "aiops.agent.runs.unresolved";

    /** 실행 1회 최대 처리 건수. */
    static final int BATCH_SIZE = 100;

    private static final Logger log = LoggerFactory.getLogger(AgentRunReconciler.class);

    private final AgentRunReconciliation reconciliation;
    private final Counter unresolved;

    public AgentRunReconciler(AgentRunReconciliation reconciliation, MeterRegistry registry) {
        this.reconciliation = Objects.requireNonNull(reconciliation, "reconciliation must not be null");
        this.unresolved = Counter.builder(UNRESOLVED)
                .description("결과 미확인 상태 기준 시간 경과로 대사가 FAILED 확정한 Run 수")
                .register(registry);
    }

    /** 대사 1회. 예외 미전파. */
    public void reconcile() {
        try {
            int failed = reconciliation.reconcileOutcomeUnknownRuns(BATCH_SIZE).size();
            unresolved.increment(failed);
        } catch (RuntimeException e) {
            log.atWarn()
                    .addKeyValue("event", "agent_run_reconciliation_failed")
                    .addKeyValue("exception.type", e.getClass().getName())
                    .setCause(e)
                    .log(
                            "agent_run_reconciliation_failed exception.type={}",
                            e.getClass().getName());
        }
    }
}
