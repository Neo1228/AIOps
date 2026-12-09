package aiops.target.orchestrator.run.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.orchestrator.agent.domain.AgentId;
import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentRunTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");
    private static final Instant T1 = T0.plusSeconds(1);
    private static final Instant T2 = T0.plusSeconds(2);

    static AgentRunRequest request() {
        return new AgentRunRequest(
                new WorkspaceId(UUID.randomUUID()),
                new AgentId(UUID.randomUUID()),
                new ConversationId(UUID.randomUUID()),
                new MessageId(UUID.randomUUID()),
                List.of(new InputMessage(MessageRole.USER, "hello")));
    }

    private static AgentRun queued() {
        return AgentRun.queue(AgentRunId.newId(), request(), new IdempotencyKey("key-1"), T0);
    }

    private static AgentRun inProgress() {
        AgentRun run = queued();
        run.reserveQuota(new ReservationId(UUID.randomUUID()), T0);
        run.start(T0);
        return run;
    }

    @Test
    void queueCreatesQueuedRunWithRequestFingerprint() {
        AgentRunRequest request = request();

        AgentRun run = AgentRun.queue(AgentRunId.newId(), request, new IdempotencyKey("key-1"), T0);

        assertThat(run.status()).isEqualTo(AgentRunStatus.QUEUED);
        assertThat(run.version()).isZero();
        assertThat(run.requestFingerprint()).isEqualTo(request.fingerprint());
        assertThat(run.workspaceId()).isEqualTo(request.workspaceId());
        assertThat(run.reservationId()).isEmpty();
        assertThat(run.completedAt()).isEmpty();
        assertThat(run.usage()).isEqualTo(TokenUsage.ZERO);
    }

    @Test
    void reserveQuotaRecordsReservationAndIncrementsVersion() {
        AgentRun run = queued();
        ReservationId reservationId = new ReservationId(UUID.randomUUID());

        run.reserveQuota(reservationId, T1);

        assertThat(run.status()).isEqualTo(AgentRunStatus.QUOTA_RESERVED);
        assertThat(run.reservationId()).contains(reservationId);
        assertThat(run.version()).isEqualTo(1);
    }

    @Test
    void stepsGetSequentialNumbersAndSelfTransition() {
        AgentRun run = inProgress();
        long before = run.version();

        AgentStep model = run.startModelCall(AgentStepId.newId(), T1);
        AgentStep tool = run.startToolCall(AgentStepId.newId(), "calculator", "call_1", T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.IN_PROGRESS);
        assertThat(run.version()).isEqualTo(before + 2);
        assertThat(model.sequence()).isEqualTo(1);
        assertThat(model.kind()).isEqualTo(AgentStepKind.MODEL_CALL);
        assertThat(tool.sequence()).isEqualTo(2);
        assertThat(tool.toolName()).contains("calculator");
        assertThat(tool.toolCallId()).contains("call_1");
        assertThat(run.steps()).containsExactly(model, tool);
        assertThat(run.stepCount()).isEqualTo(2);
    }

    @Test
    void usageSumsModelCallSteps() {
        AgentRun run = inProgress();
        run.startModelCall(AgentStepId.newId(), T1)
                .completeModelCall(UUID.randomUUID(), "qwen2.5:1.5b", new TokenUsage(100, 20), T1);
        run.startToolCall(AgentStepId.newId(), "calculator", "call_1", T1).completeToolCall(UUID.randomUUID(), T1);
        run.startModelCall(AgentStepId.newId(), T2)
                .completeModelCall(UUID.randomUUID(), "qwen2.5:1.5b", new TokenUsage(150, 30), T2);

        assertThat(run.usage()).isEqualTo(new TokenUsage(250, 50));
    }

    @Test
    void completeRecordsOutputAndCompletionTime() {
        AgentRun run = inProgress();

        run.complete("answer", T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.COMPLETED);
        assertThat(run.output()).contains("answer");
        assertThat(run.completedAt()).contains(T2);
    }

    @Test
    void markIncompleteRecordsReason() {
        AgentRun run = inProgress();

        run.markIncomplete(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED, T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.completedAt()).contains(T2);
    }

    @Test
    void reachStepLimitRecordsFinalizationOutputAfterExtraModelCallStep() {
        AgentRun run = inProgress();
        run.startToolCall(AgentStepId.newId(), "calculator", "call_1", T1);
        AgentStep finalization = run.startModelCall(AgentStepId.newId(), T1);
        finalization.completeModelCall(UUID.randomUUID(), "gpt", new TokenUsage(7, 3), T2);

        run.reachStepLimit("partial answer", T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.output()).contains("partial answer");
        assertThat(run.error()).isEmpty();
        assertThat(run.stepCount()).isEqualTo(2);
        assertThat(run.usage()).isEqualTo(new TokenUsage(7, 3));
        assertThat(run.completedAt()).contains(T2);
    }

    @Test
    void reachStepLimitWithoutOutputKeepsOutputEmptyAndRequiresRunningRun() {
        AgentRun run = inProgress();

        run.reachStepLimit(null, T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.MAX_STEPS_EXCEEDED);
        assertThat(run.output()).isEmpty();
        assertThatThrownBy(() -> queued().reachStepLimit("x", T1)).isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void reachOutputLimitRecordsTruncatedOutputAsIncomplete() {
        AgentRun run = inProgress();

        run.reachOutputLimit("partial", T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.INCOMPLETE);
        assertThat(run.incompleteReason()).contains(AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED);
        assertThat(run.output()).contains("partial");
        assertThat(run.error()).isEmpty();
        assertThat(run.completedAt()).contains(T2);
    }

    @Test
    void outputLimitReasonRequiresTruncatedOutputAndRunningRun() {
        assertThatThrownBy(() -> inProgress().markIncomplete(AgentRunIncompleteReason.OUTPUT_LIMIT_REACHED, T2))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> queued().reachOutputLimit("partial", T1))
                .isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void failRecordsErrorFromAnyRunningStatus() {
        ErrorDetail error = new ErrorDetail("UPSTREAM_UNAVAILABLE", "upstream responded with status 502");
        for (AgentRun run : List.of(queued(), inProgress())) {
            run.fail(error, T2);

            assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
            assertThat(run.error()).contains(error);
            assertThat(run.completedAt()).contains(T2);
        }
    }

    @Test
    void rejectIsOnlyAllowedBeforeQuotaReservation() {
        ErrorDetail error = new ErrorDetail("QUOTA_EXCEEDED", "workspace quota exceeded");
        AgentRun run = queued();

        run.reject(error, T1);

        assertThat(run.status()).isEqualTo(AgentRunStatus.REJECTED);
        assertThat(run.error()).contains(error);
        assertThatThrownBy(() -> inProgress().reject(error, T1)).isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void outcomeUnknownKeepsRunOpenWithoutCompletionTime() {
        AgentRun run = inProgress();
        ErrorDetail error = new ErrorDetail("UPSTREAM_TIMEOUT", "upstream request timed out");

        run.markOutcomeUnknown(error, T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.OUTCOME_UNKNOWN);
        assertThat(run.status().isTerminal()).isFalse();
        assertThat(run.error()).contains(error);
        assertThat(run.completedAt()).isEmpty();
    }

    @Test
    void failUnresolvedOutcomeFailsOutcomeUnknownRunWithOutcomeUnresolved() {
        AgentRun run = inProgress();
        run.markOutcomeUnknown(new ErrorDetail("UPSTREAM_TIMEOUT", "upstream request timed out"), T1);
        long version = run.version();

        run.failUnresolvedOutcome(T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.FAILED);
        assertThat(run.error().map(ErrorDetail::code)).contains(ErrorDetail.OUTCOME_UNRESOLVED);
        assertThat(run.completedAt()).contains(T2);
        assertThat(run.updatedAt()).isEqualTo(T2);
        assertThat(run.version()).isEqualTo(version + 1);
        assertThat(run.reservationId()).isPresent();
    }

    @Test
    void failUnresolvedOutcomeIsOnlyAllowedFromOutcomeUnknown() {
        AgentRun running = inProgress();

        assertThatThrownBy(() -> running.failUnresolvedOutcome(T1))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(running.status()).isEqualTo(AgentRunStatus.IN_PROGRESS);
        assertThat(running.error()).isEmpty();

        AgentRun queued = queued();
        assertThatThrownBy(() -> queued.failUnresolvedOutcome(T1)).isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void cancelIsAllowedUntilTerminalStatus() {
        AgentRun run = inProgress();

        run.cancel(T2);

        assertThat(run.status()).isEqualTo(AgentRunStatus.CANCELLED);
        assertThat(run.completedAt()).contains(T2);
        assertThatThrownBy(() -> run.cancel(T2)).isInstanceOfSatisfying(IllegalStatusTransitionException.class, e -> {
            assertThat(e.entity()).isEqualTo("AgentRun");
            assertThat(e.entityId()).contains(run.id().toString());
        });
    }

    @Test
    void stepCannotStartOutsideInProgress() {
        AgentRun run = queued();

        assertThatThrownBy(() -> run.startModelCall(AgentStepId.newId(), T1))
                .isInstanceOf(IllegalStatusTransitionException.class);
        assertThat(run.stepCount()).isZero();
        assertThat(run.version()).isZero();
    }

    @Test
    void stepCannotStartAfterCompletion() {
        AgentRun run = inProgress();
        run.complete("done", T1);

        assertThatThrownBy(() -> run.startToolCall(AgentStepId.newId(), "calculator", "call_1", T2))
                .isInstanceOf(IllegalStatusTransitionException.class);
    }
}
