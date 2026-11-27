package aiops.target.orchestrator.run.api;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.application.AgentRunReconciliation;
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
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.shared.kernel.IdempotencyKey;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentRunReconcilerTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration AFTER = Duration.ofMinutes(2);

    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final RecordingQuotaClient quota = new RecordingQuotaClient();
    private final FixedClock clock = new FixedClock(T0);
    private final SimpleMeterRegistry registry = new SimpleMeterRegistry();

    private AgentRunReconciler reconciler(Clock reconciliationClock) {
        return new AgentRunReconciler(
                new AgentRunReconciliation(runs, quota, new InMemoryTransactions(runs), reconciliationClock, AFTER),
                registry);
    }

    private double unresolved() {
        return registry.get(AgentRunReconciler.UNRESOLVED).counter().count();
    }

    private void storeOutcomeUnknown() {
        AgentRunRequest request = new AgentRunRequest(
                new WorkspaceId(UUID.randomUUID()),
                new AgentId(UUID.randomUUID()),
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, "hi")));
        AgentRun run = AgentRun.queue(
                AgentRunId.newId(),
                request,
                new IdempotencyKey(UUID.randomUUID().toString()),
                T0);
        runs.add(run, "createAgentRun");
        run.reserveQuota(new ReservationId(UUID.randomUUID()), T0);
        runs.update(run, AgentRunStatus.QUEUED, "test");
        run.start(T0);
        runs.update(run, AgentRunStatus.QUOTA_RESERVED, "test");
        run.markOutcomeUnknown(new ErrorDetail(ErrorDetail.UPSTREAM_TIMEOUT, "upstream request timed out"), T0);
        runs.update(run, AgentRunStatus.IN_PROGRESS, "test");
    }

    @Test
    void countsRunsFailedByReconciliation() {
        storeOutcomeUnknown();
        storeOutcomeUnknown();
        AgentRunReconciler reconciler = reconciler(clock);
        clock.advance(AFTER);

        reconciler.reconcile();

        assertThat(unresolved()).isEqualTo(2.0);
        assertThat(quota.released).hasSize(2);

        reconciler.reconcile();

        assertThat(unresolved()).isEqualTo(2.0);
    }

    @Test
    void swallowsReconciliationFailure() {
        storeOutcomeUnknown();
        AgentRunReconciler reconciler = reconciler(new FailingClock());

        reconciler.reconcile();

        assertThat(unresolved()).isZero();
        assertThat(quota.released).isEmpty();
    }

    /** 시각 조회마다 실패하는 시계 (대사 1회 실패 재현). */
    private static final class FailingClock extends Clock {

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            throw new IllegalStateException("clock unavailable");
        }
    }
}
