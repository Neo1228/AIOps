package aiops.target.orchestrator.run.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.orchestrator.fixture.FixedClock;
import aiops.target.orchestrator.fixture.InMemoryTransactions;
import aiops.target.orchestrator.run.domain.AgentRun;
import aiops.target.orchestrator.run.domain.AgentRunId;
import aiops.target.orchestrator.run.domain.AgentRunNotFoundException;
import aiops.target.orchestrator.run.domain.AgentRunRequest;
import aiops.target.orchestrator.run.domain.AgentRunStatus;
import aiops.target.orchestrator.run.domain.ConversationId;
import aiops.target.orchestrator.run.domain.Downstream;
import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamFailure;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;
import aiops.target.orchestrator.run.domain.IdempotencyKey;
import aiops.target.orchestrator.run.domain.InputMessage;
import aiops.target.orchestrator.run.domain.MessageId;
import aiops.target.orchestrator.run.domain.MessageRole;
import aiops.target.orchestrator.run.domain.ReservationId;
import aiops.target.orchestrator.run.domain.WorkspaceId;
import aiops.target.orchestrator.run.infrastructure.InMemoryAgentRunRepository;
import aiops.target.orchestrator.run.infrastructure.RecordingQuotaClient;
import aiops.target.shared.web.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentRunServiceTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");

    private final InMemoryAgentRunRepository runs = new InMemoryAgentRunRepository();
    private final RecordingQuotaClient quota = new RecordingQuotaClient();
    private final AgentRunService service =
            new AgentRunService(runs, quota, new InMemoryTransactions(runs), new FixedClock(T0));

    /** 저장소에 status까지 진행된 Run 저장. */
    private AgentRun stored(AgentRunStatus status) {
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
        if (status == AgentRunStatus.QUEUED) {
            return run;
        }
        advance(run, r -> r.reserveQuota(new ReservationId(UUID.randomUUID()), T0));
        if (status == AgentRunStatus.QUOTA_RESERVED) {
            return run;
        }
        advance(run, r -> r.start(T0));
        if (status == AgentRunStatus.COMPLETED) {
            advance(run, r -> r.complete("done", T0));
        }
        return run;
    }

    private void advance(AgentRun run, java.util.function.Consumer<AgentRun> transition) {
        AgentRunStatus from = run.status();
        transition.accept(run);
        assertThat(runs.update(run, from, "test")).isTrue();
    }

    @Test
    void cancelsRunningRunAndReleasesReservation() {
        for (AgentRunStatus status :
                List.of(AgentRunStatus.QUEUED, AgentRunStatus.QUOTA_RESERVED, AgentRunStatus.IN_PROGRESS)) {
            AgentRun run = stored(status);

            AgentRun cancelled = service.cancelAgentRun(run.id(), Optional.empty());

            assertThat(cancelled.status()).isEqualTo(AgentRunStatus.CANCELLED);
            assertThat(runs.findById(run.id()).orElseThrow().status()).isEqualTo(AgentRunStatus.CANCELLED);
            assertThat(runs.runHistory(run.id()).getLast().reason()).isEqualTo("cancelAgentRun");
            run.reservationId().ifPresent(id -> assertThat(quota.released).contains(id));
        }
        assertThat(quota.released).hasSize(2);
    }

    @Test
    void repeatedCancelRetriesReleaseIdempotently() {
        AgentRun run = stored(AgentRunStatus.IN_PROGRESS);
        service.cancelAgentRun(run.id(), Optional.empty());

        AgentRun again = service.cancelAgentRun(run.id(), Optional.empty());

        assertThat(again.status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(quota.released).hasSize(2).containsOnly(run.reservationId().orElseThrow());
    }

    @Test
    void cancelOfFinishedRunIsIllegalTransition() {
        AgentRun run = stored(AgentRunStatus.COMPLETED);

        assertThatThrownBy(() -> service.cancelAgentRun(run.id(), Optional.empty()))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(quota.released).isEmpty();
    }

    @Test
    void cancelKeepsCancelledStatusWhenReleaseFails() {
        AgentRun run = stored(AgentRunStatus.IN_PROGRESS);
        quota.failRelease(new DownstreamFailedException(
                Downstream.USAGE_SERVICE, DownstreamFailure.TIMED_OUT, "upstream request timed out"));

        assertThatThrownBy(() -> service.cancelAgentRun(run.id(), Optional.empty()))
                .isInstanceOf(DownstreamFailedException.class);
        assertThat(runs.findById(run.id()).orElseThrow().status()).isEqualTo(AgentRunStatus.CANCELLED);
    }

    @Test
    void cancelIgnoresRejectedReleaseOfClosedReservation() {
        AgentRun run = stored(AgentRunStatus.IN_PROGRESS);
        quota.failRelease(new DownstreamRejectedException(
                Downstream.USAGE_SERVICE, "ILLEGAL_STATUS_TRANSITION", 409, "reservation is EXPIRED"));

        assertThat(service.cancelAgentRun(run.id(), Optional.empty()).status()).isEqualTo(AgentRunStatus.CANCELLED);
    }

    @Test
    void getOfUnknownRunIsNotFound() {
        assertThatThrownBy(() -> service.getAgentRun(AgentRunId.newId())).isInstanceOf(AgentRunNotFoundException.class);
    }
}
