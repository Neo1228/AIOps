package aiops.target.orchestrator.run.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class AgentStepTests {

    private static final Instant T0 = Instant.parse("2026-11-27T10:00:00Z");
    private static final Instant T1 = T0.plusMillis(1500);
    private static final AgentRunId RUN = AgentRunId.newId();

    @Test
    void modelCallCompletionRecordsInvocationModelAndUsage() {
        AgentStep step = AgentStep.startModelCall(AgentStepId.newId(), RUN, 1, T0);
        UUID invocationId = UUID.randomUUID();

        step.completeModelCall(invocationId, "qwen2.5:1.5b", new TokenUsage(10, 5), T1);

        assertThat(step.status()).isEqualTo(AgentStepStatus.COMPLETED);
        assertThat(step.invocationId()).contains(invocationId);
        assertThat(step.model()).contains("qwen2.5:1.5b");
        assertThat(step.usage()).isEqualTo(new TokenUsage(10, 5));
        assertThat(step.startedAt()).isEqualTo(T0);
        assertThat(step.completedAt()).contains(T1);
        assertThat(step.toolName()).isEmpty();
    }

    @Test
    void toolCallCompletionRecordsInvocationWithoutUsage() {
        AgentStep step = AgentStep.startToolCall(AgentStepId.newId(), RUN, 2, "calculator", "call_1", T0);
        UUID invocationId = UUID.randomUUID();

        step.completeToolCall(invocationId, T1);

        assertThat(step.status()).isEqualTo(AgentStepStatus.COMPLETED);
        assertThat(step.invocationId()).contains(invocationId);
        assertThat(step.usage()).isEqualTo(TokenUsage.ZERO);
        assertThat(step.model()).isEmpty();
    }

    @Test
    void completionMustMatchStepKind() {
        AgentStep model = AgentStep.startModelCall(AgentStepId.newId(), RUN, 1, T0);
        AgentStep tool = AgentStep.startToolCall(AgentStepId.newId(), RUN, 2, "calculator", "call_1", T0);

        assertThatThrownBy(() -> model.completeToolCall(UUID.randomUUID(), T1))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> tool.completeModelCall(UUID.randomUUID(), "m", TokenUsage.ZERO, T1))
                .isInstanceOf(IllegalStateException.class);
    }

    @Test
    void failAndTimeOutRecordError() {
        ErrorDetail error = new ErrorDetail("UPSTREAM_TIMEOUT", "upstream request timed out");
        AgentStep failed = AgentStep.startModelCall(AgentStepId.newId(), RUN, 1, T0);
        AgentStep timedOut = AgentStep.startModelCall(AgentStepId.newId(), RUN, 1, T0);

        failed.fail(error, T1);
        timedOut.timeOut(error, T1);

        assertThat(failed.status()).isEqualTo(AgentStepStatus.FAILED);
        assertThat(failed.error()).contains(error);
        assertThat(timedOut.status()).isEqualTo(AgentStepStatus.TIMED_OUT);
        assertThat(timedOut.error()).contains(error);
    }

    @Test
    void terminalStepIsImmutable() {
        AgentStep step = AgentStep.startModelCall(AgentStepId.newId(), RUN, 1, T0);
        step.completeModelCall(UUID.randomUUID(), "m", TokenUsage.ZERO, T1);

        assertThatThrownBy(() -> step.fail(new ErrorDetail("INTERNAL_ERROR", "x"), T1))
                .isInstanceOfSatisfying(
                        IllegalStatusTransitionException.class,
                        e -> assertThat(e.entityId()).contains(step.id().toString()));
    }

    @Test
    void toolCallRequiresToolNameAndCallId() {
        assertThatThrownBy(() -> AgentStep.restore(
                        AgentStepId.newId(),
                        RUN,
                        1,
                        AgentStepKind.TOOL_CALL,
                        AgentStepStatus.IN_PROGRESS,
                        null,
                        null,
                        null,
                        null,
                        TokenUsage.ZERO,
                        null,
                        T0,
                        null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> AgentStep.startModelCall(AgentStepId.newId(), RUN, 0, T0))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
