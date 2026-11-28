package aiops.target.orchestrator.run.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunRepository;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.AgentStep;
import aiops.target.orchestrator.run.domain.AgentStepStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.ErrorDetail;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.shared.kernel.IdempotencyKey;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Consumer;
import org.junit.jupiter.api.Test;

class AgentRunReconciliationTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");
    private static final Duration AFTER = Duration.ofMinutes(2);

    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final RecordingQuotaClient quota = new RecordingQuotaClient();
    private final FixedClock clock = new FixedClock(T0);
    private final AgentRunReconciliation reconciliation = reconciliation(runs);

    private AgentRunReconciliation reconciliation(AgentRunRepository repository) {
        return new AgentRunReconciliation(repository, quota, new InMemoryTransactions(runs), clock, AFTER);
    }

    /** 현재 시계 시각에 OUTCOME_UNKNOWN 진입한 Run 저장. */
    private AgentRun storedOutcomeUnknown() {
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
        ErrorDetail timeout = new ErrorDetail(ErrorDetail.UPSTREAM_TIMEOUT, "upstream request timed out");
        advance(run, r -> r.markOutcomeUnknown(timeout, now));
        return run;
    }

    private void advance(AgentRun run, Consumer<AgentRun> transition) {
        AgentRunStatus from = run.status();
        transition.accept(run);
        assertThat(runs.update(run, from, "test")).isTrue();
    }

    private AgentRun reloaded(AgentRun run) {
        return runs.findById(run.id()).orElseThrow();
    }

    @Test
    void failsOutcomeUnknownRunOlderThanAfterAndReleasesReservation() {
        AgentRun run = storedOutcomeUnknown();
        clock.advance(AFTER);

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(100);

        assertThat(failed).extracting(AgentRun::id).containsExactly(run.id());
        AgentRun stored = reloaded(run);
        assertThat(stored.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(stored.error().map(ErrorDetail::code)).contains(ErrorDetail.OUTCOME_UNRESOLVED);
        assertThat(stored.completedAt()).contains(T0.plus(AFTER));
        assertThat(quota.released).containsExactly(run.reservationId().orElseThrow());
        assertThat(quota.captured).isEmpty();
        assertThat(runs.runHistory(run.id()))
                .last()
                .isEqualTo(new InMemoryAgentRunRepository.History(
                        run.id().value(), "OUTCOME_UNKNOWN", "FAILED", ErrorDetail.OUTCOME_UNRESOLVED));
    }

    @Test
    void leavesOutcomeUnknownRunYoungerThanAfter() {
        AgentRun run = storedOutcomeUnknown();
        clock.advance(AFTER.minusMillis(1));

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(100);

        assertThat(failed).isEmpty();
        assertThat(reloaded(run).status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void cutoffIsMeasuredFromOutcomeUnknownEntryNotCreation() {
        AgentRun old = storedOutcomeUnknown();
        clock.advance(Duration.ofMinutes(1));
        AgentRun young = storedOutcomeUnknown();
        clock.advance(Duration.ofMinutes(1));

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(100);

        assertThat(failed).extracting(AgentRun::id).containsExactly(old.id());
        assertThat(reloaded(young).status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
    }

    @Test
    void processesAtMostLimitOldestFirst() {
        AgentRun first = storedOutcomeUnknown();
        clock.advance(Duration.ofSeconds(1));
        AgentRun second = storedOutcomeUnknown();
        clock.advance(AFTER);

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(1);

        assertThat(failed).extracting(AgentRun::id).containsExactly(first.id());
        assertThat(reloaded(second).status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
    }

    @Test
    void ignoresRunsInOtherStatuses() {
        AgentRun run = storedOutcomeUnknown();
        advance(run, r -> r.fail(new ErrorDetail(ErrorDetail.INTERNAL_ERROR, "internal error"), clock.instant()));
        clock.advance(AFTER);

        assertThat(reconciliation.reconcileOutcomeUnknownRuns(100)).isEmpty();
        assertThat(reloaded(run).error().map(ErrorDetail::code)).contains(ErrorDetail.INTERNAL_ERROR);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void releaseFailureKeepsRunFailed() {
        AgentRun run = storedOutcomeUnknown();
        clock.advance(AFTER);
        quota.failRelease(new DownstreamFailedException(
                Downstream.USAGE_SERVICE, DownstreamFailure.TIMED_OUT, "upstream request timed out"));

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(100);

        assertThat(failed).extracting(AgentRun::id).containsExactly(run.id());
        assertThat(reloaded(run).status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void releaseRejectionKeepsRunFailed() {
        AgentRun run = storedOutcomeUnknown();
        clock.advance(AFTER);
        quota.failRelease(new DownstreamRejectedException(
                Downstream.USAGE_SERVICE, "ILLEGAL_STATUS_TRANSITION", 409, "reservation already expired"));

        List<AgentRun> failed = reconciliation.reconcileOutcomeUnknownRuns(100);

        assertThat(failed).extracting(AgentRun::id).containsExactly(run.id());
        assertThat(reloaded(run).status()).isEqualTo(AgentRunStatus.FAILED);
    }

    @Test
    void concurrentTransitionWinsAndRunIsSkipped() {
        AgentRun run = storedOutcomeUnknown();
        clock.advance(AFTER);
        AgentRunRepository racing = new ConcurrentlyReconciledRepository(runs, clock.instant());

        List<AgentRun> failed = reconciliation(racing).reconcileOutcomeUnknownRuns(100);

        assertThat(failed).isEmpty();
        assertThat(reloaded(run).status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(runs.runHistory(run.id()))
                .filteredOn(h -> "FAILED".equals(h.to()))
                .hasSize(1);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void rejectsNonPositiveLimit() {
        assertThatThrownBy(() -> reconciliation.reconcileOutcomeUnknownRuns(0))
                .isInstanceOf(IllegalArgumentException.class);
    }

    /** 조회 직후 다른 인스턴스가 같은 Run을 먼저 실패 확정하는 저장소 (조건부 갱신 충돌 재현). */
    private static final class ConcurrentlyReconciledRepository implements AgentRunRepository {

        private final InMemoryAgentRunRepository delegate;
        private final Instant now;

        ConcurrentlyReconciledRepository(InMemoryAgentRunRepository delegate, Instant now) {
            this.delegate = delegate;
            this.now = now;
        }

        @Override
        public Optional<AgentRun> findById(AgentRunId id) {
            Optional<AgentRun> found = delegate.findById(id);
            AgentRun other = delegate.findById(id).orElseThrow();
            other.failUnresolvedOutcome(now);
            delegate.update(other, AgentRunStatus.OUTCOME_UNKNOWN, ErrorDetail.OUTCOME_UNRESOLVED);
            return found;
        }

        @Override
        public Optional<AgentRun> findByIdempotencyKey(IdempotencyKey idempotencyKey) {
            return delegate.findByIdempotencyKey(idempotencyKey);
        }

        @Override
        public List<AgentRunId> listOutcomeUnknownRunIds(Instant updatedBefore, int limit) {
            return delegate.listOutcomeUnknownRunIds(updatedBefore, limit);
        }

        @Override
        public long countOutcomeUnknownRuns() {
            return delegate.countOutcomeUnknownRuns();
        }

        @Override
        public boolean add(AgentRun run, String reason) {
            return delegate.add(run, reason);
        }

        @Override
        public boolean update(AgentRun run, AgentRunStatus expectedStatus, String reason) {
            return delegate.update(run, expectedStatus, reason);
        }

        @Override
        public void addStep(AgentStep step, String reason) {
            delegate.addStep(step, reason);
        }

        @Override
        public boolean updateStep(AgentStep step, AgentStepStatus expectedStatus, String reason) {
            return delegate.updateStep(step, expectedStatus, reason);
        }
    }
}
