package aiops.target.llmgateway.invocation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.llmgateway.invocation.domain.ModelInvocationId;
import aiops.target.llmgateway.invocation.domain.ModelMessage;
import aiops.target.llmgateway.invocation.domain.ModelMessageRole;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import aiops.target.llmgateway.invocation.infrastructure.FixedModelProvider;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class InMemoryIdempotencyStoreTests {

    private static final Duration RETENTION = Duration.ofMinutes(10);
    private static final IdempotencyKey KEY = new IdempotencyKey("key-1");

    private final FixedClock clock = new FixedClock(Instant.parse("2026-11-27T10:00:00Z"));
    private final IdempotencyStore records = new InMemoryIdempotencyStore(clock, RETENTION);
    private final InvokeModelCommand command = new InvokeModelCommand(
            new WorkspaceId(UUID.randomUUID()),
            new AgentRunId(UUID.randomUUID()),
            new ReservationId(UUID.randomUUID()),
            new ModelPrompt(
                    new ModelAlias("aiops-chat-small"),
                    List.of(new ModelMessage(ModelMessageRole.USER, "hi", null, null)),
                    List.of(),
                    null));
    private final AtomicInteger executions = new AtomicInteger();

    private ModelInvocation newInvocation() {
        executions.incrementAndGet();
        return new ModelInvocation(
                new ModelInvocationId(UUID.randomUUID()),
                command.runId(),
                command.prompt().model(),
                FixedModelProvider.DEFAULT_COMPLETION,
                clock.instant(),
                clock.instant());
    }

    @Test
    void rejectsSameKeyWhileFirstRequestIsInProgress() {
        assertThatThrownBy(
                        () -> records.execute(KEY, command, () -> records.execute(KEY, command, this::newInvocation)))
                .isInstanceOf(IdempotencyRequestInProgressException.class);
        assertThat(executions).hasValue(0);
    }

    @Test
    void keepsResultWithinRetention() {
        ModelInvocation first = records.execute(KEY, command, this::newInvocation);
        clock.advance(RETENTION.minusSeconds(1));

        assertThat(records.execute(KEY, command, this::newInvocation)).isEqualTo(first);
        assertThat(executions).hasValue(1);
    }

    @Test
    void forgetsResultAfterRetention() {
        ModelInvocation first = records.execute(KEY, command, this::newInvocation);
        clock.advance(RETENTION.plusSeconds(1));

        assertThat(records.execute(KEY, command, this::newInvocation)).isNotEqualTo(first);
        assertThat(executions).hasValue(2);
        assertThat(records.size()).isEqualTo(1);
    }

    @Test
    void rejectsNonPositiveRetention() {
        assertThatThrownBy(() -> new InMemoryIdempotencyStore(clock, Duration.ZERO))
                .isInstanceOf(IllegalArgumentException.class);
    }

    /** 테스트 대역: 고정 시각 시계. {@link #advance}로만 시각 이동. */
    private static final class FixedClock extends Clock {

        private Instant now;

        FixedClock(Instant now) {
            this.now = now;
        }

        void advance(Duration duration) {
            now = now.plus(duration);
        }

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
            return now;
        }
    }
}
