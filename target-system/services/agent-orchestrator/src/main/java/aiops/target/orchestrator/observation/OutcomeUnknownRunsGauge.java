package aiops.target.orchestrator.observation;

import aiops.target.orchestrator.run.domain.AgentRunRepository;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * 결과 미확인 Run 게이지 {@code aiops.agent.runs.outcome_unknown} (Prometheus {@code aiops_agent_runs_outcome_unknown}): 현재
 * OUTCOME_UNKNOWN 상태 Run 수, DB 기준.
 *
 * <p>조회 비용 제한: 수집(scrape) 시점에 마지막 조회가 {@code maxAge} 이내면 캐시 값 반환, 아니면 DB 재조회. 조회 실패 시 NaN(값 없음)과 경고 로그,
 * 다음 수집에서 재조회. 태그 없음 (공통 태그 {@code application} 외).
 */
public final class OutcomeUnknownRunsGauge {

    static final String OUTCOME_UNKNOWN = "aiops.agent.runs.outcome_unknown";

    /** 캐시 최대 지연 (공유 계약: 최대 5s). */
    public static final Duration DEFAULT_MAX_AGE = Duration.ofSeconds(5);

    private static final Logger log = LoggerFactory.getLogger(OutcomeUnknownRunsGauge.class);

    private final AgentRunRepository runs;
    private final Clock clock;
    private final Duration maxAge;
    private final Object lock = new Object();

    private Instant countedAt;
    private double count = Double.NaN;

    public OutcomeUnknownRunsGauge(AgentRunRepository runs, Clock clock, Duration maxAge, MeterRegistry registry) {
        this.runs = Objects.requireNonNull(runs, "runs must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.maxAge = Objects.requireNonNull(maxAge, "maxAge must not be null");
        if (maxAge.isNegative()) {
            throw new IllegalArgumentException("maxAge must not be negative");
        }
        Gauge.builder(OUTCOME_UNKNOWN, this, OutcomeUnknownRunsGauge::value)
                .description("현재 결과 미확인(OUTCOME_UNKNOWN) 상태 Run 수. DB 기준, 캐시 최대 5s")
                .register(registry);
    }

    /** 현재 OUTCOME_UNKNOWN Run 수. 캐시 만료 시 DB 재조회, 조회 실패 시 NaN. */
    public double value() {
        synchronized (lock) {
            Instant now = clock.instant();
            if (countedAt != null && Duration.between(countedAt, now).compareTo(maxAge) < 0) {
                return count;
            }
            try {
                count = runs.countOutcomeUnknownRuns();
                countedAt = now;
            } catch (RuntimeException e) {
                count = Double.NaN;
                countedAt = null;
                log.atWarn()
                        .addKeyValue("event", "outcome_unknown_run_count_failed")
                        .addKeyValue("exception.type", e.getClass().getName())
                        .setCause(e)
                        .log(
                                "outcome_unknown_run_count_failed exception.type={}",
                                e.getClass().getName());
            }
            return count;
        }
    }
}
