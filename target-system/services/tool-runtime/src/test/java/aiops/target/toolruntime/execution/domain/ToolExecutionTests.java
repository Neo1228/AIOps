package aiops.target.toolruntime.execution.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.IllegalStatusTransitionException;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class ToolExecutionTests {

    private static final Instant START = Instant.parse("2026-11-27T10:00:00Z");
    private static final Instant END = START.plusMillis(30);

    private final ToolExecution started = ToolExecution.start(
            UUID.randomUUID(),
            new ToolExecutionRequest(UUID.randomUUID(), UUID.randomUUID(), "call_1", new ToolName("echo"), Map.of()),
            START);

    @Test
    void startsInProgressWithoutCompletionTime() {
        assertThat(started.status()).isEqualTo(ToolExecutionStatus.IN_PROGRESS);
        assertThat(started.completedAt()).isNull();
        assertThat(started.output()).isEmpty();
    }

    @Test
    void movesToEachTerminalStatusOnce() {
        assertThat(started.complete(Map.of("a", 1), END))
                .satisfies(e -> assertThat(e.status()).isEqualTo(ToolExecutionStatus.COMPLETED))
                .satisfies(e -> assertThat(e.output()).containsEntry("a", 1))
                .satisfies(e -> assertThat(e.completedAt()).isEqualTo(END));
        assertThat(started.fail(END).status()).isEqualTo(ToolExecutionStatus.FAILED);
        assertThat(started.timeOut(END).status()).isEqualTo(ToolExecutionStatus.TIMED_OUT);

        ToolExecution timedOut = started.timeOut(END);
        assertThatThrownBy(() -> timedOut.complete(Map.of(), END)).isInstanceOf(IllegalStatusTransitionException.class);
    }

    @Test
    void terminalStatusesHaveNoNextStatus() {
        for (ToolExecutionStatus status : ToolExecutionStatus.values()) {
            assertThat(status.isTerminal()).isEqualTo(status != ToolExecutionStatus.IN_PROGRESS);
        }
    }

    @Test
    void rejectsInvalidToolCallId() {
        assertThatThrownBy(() -> new ToolExecutionRequest(
                        UUID.randomUUID(), UUID.randomUUID(), "x".repeat(65), new ToolName("echo"), Map.of()))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
