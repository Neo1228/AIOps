package aiops.target.orchestrator.observation;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.shared.kernel.IdempotencyKey;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.function.Consumer;
import org.junit.jupiter.api.Test;

class OutcomeUnknownRunsGaugeTests {

    private static final Instant T0 = Instant.parse("2026-11-28T10:00:00Z");

    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final FixedClock clock = new FixedClock(T0);
    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();
    private final OutcomeUnknownRunsGauge gauge =
            new OutcomeUnknownRunsGauge(runs, clock, OutcomeUnknownRunsGauge.DEFAULT_MAX_AGE, registry);

    @Test
    void countsOnlyRunsInOutcomeUnknown() {
        storedRun(true);
        storedRun(true);
        storedRun(false);

        assertThat(registeredValue()).isEqualTo(2.0);
    }

    @Test
    void reportsZeroWhenNoRunIsOutcomeUnknown() {
        storedRun(false);

        assertThat(registeredValue()).isZero();
    }

    @Test
    void reusesCachedCountWithinMaxAge() {
        storedRun(true);
        assertThat(registeredValue()).isEqualTo(1.0);

        storedRun(true);
        clock.advance(OutcomeUnknownRunsGauge.DEFAULT_MAX_AGE.minusMillis(1));

        assertThat(registeredValue()).isEqualTo(1.0);
    }

    @Test
    void recountsWhenCacheIsOlderThanMaxAge() {
        storedRun(true);
        assertThat(registeredValue()).isEqualTo(1.0);

        storedRun(true);
        clock.advance(OutcomeUnknownRunsGauge.DEFAULT_MAX_AGE);

        assertThat(registeredValue()).isEqualTo(2.0);
    }

    private double registeredValue() {
        return registry.get("aiops.agent.runs.outcome_unknown").gauge().value();
    }

    /** 저장된 Run: {@code outcomeUnknown}이면 OUTCOME_UNKNOWN, 아니면 IN_PROGRESS. */
    private void storedRun(boolean outcomeUnknown) {
        AgentRunRequest request = new AgentRunRequest(
                new WorkspaceId(UUID.randomUUID()),
                new AgentId(UUID.randomUUID()),
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, "hi")));
        Instant now = clock.instant();
        AgentRun run = AgentRun.queue(
                AgentRunId.newId(),
                request,
                new IdempotencyKey(UUID.randomUUID().toString()),
                now);
        runs.add(run, "createAgentRun");
        advance(run, r -> r.reserveQuota(new ReservationId(UUID.randomUUID()), now));
        advance(run, r -> r.start(now));
        if (outcomeUnknown) {
            ErrorDetail timeout = new ErrorDetail(ErrorDetail.UPSTREAM_TIMEOUT, "upstream request timed out");
            advance(run, r -> r.markOutcomeUnknown(timeout, now));
        }
    }

    private void advance(AgentRun run, Consumer<AgentRun> transition) {
        AgentRunStatus from = run.status();
        transition.accept(run);
        assertThat(runs.update(run, from, "test")).isTrue();
    }
}
