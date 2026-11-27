package aiops.target.llmgateway.invocation.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.InvocationStatus;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import aiops.target.llmgateway.invocation.domain.ModelMessage;
import aiops.target.llmgateway.invocation.domain.ModelMessageRole;
import aiops.target.llmgateway.invocation.domain.ModelNotFoundException;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelProviderFailedException;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.ProviderFailure;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import aiops.target.llmgateway.invocation.infrastructure.FixedModelProvider;
import aiops.target.llmgateway.invocation.infrastructure.RecordingModelUsageEventPublisher;
import aiops.target.shared.web.IdempotencyKeyReusedException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class ModelInvocationServiceTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final Traceparent TRACEPARENT =
            new Traceparent("00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01");

    private final FixedModelProvider provider = new FixedModelProvider();
    private final RecordingModelUsageEventPublisher publisher = new RecordingModelUsageEventPublisher();
    private final Clock clock = Clock.fixed(NOW, ZoneOffset.UTC);
    private final ModelInvocationService service = new ModelInvocationService(
            provider, publisher, new InMemoryIdempotencyStore(clock, Duration.ofMinutes(10)), clock);

    private static InvokeModelCommand command(String content) {
        return new InvokeModelCommand(
                new WorkspaceId(UUID.randomUUID()),
                new AgentRunId(UUID.randomUUID()),
                new ReservationId(UUID.randomUUID()),
                new ModelPrompt(
                        new ModelAlias("aiops-chat-small"),
                        List.of(new ModelMessage(ModelMessageRole.USER, content, null, null)),
                        List.of(),
                        null));
    }

    @Test
    void returnsCompletedInvocationWithProviderUsage() {
        InvokeModelCommand command = command("2+2?");

        ModelInvocation invocation =
                service.invokeModel(new IdempotencyKey("key-1"), command, Optional.of(TRACEPARENT));

        assertThat(invocation.status()).isEqualTo(InvocationStatus.COMPLETED);
        assertThat(invocation.runId()).isEqualTo(command.runId());
        assertThat(invocation.requestModel()).isEqualTo(new ModelAlias("aiops-chat-small"));
        assertThat(invocation.completion()).isEqualTo(FixedModelProvider.DEFAULT_COMPLETION);
        assertThat(invocation.startedAt()).isEqualTo(NOW);
        assertThat(invocation.completedAt()).isEqualTo(NOW);
        assertThat(provider.calls()).singleElement().satisfies(call -> {
            assertThat(call.prompt()).isEqualTo(command.prompt());
            assertThat(call.traceparent()).contains(TRACEPARENT);
        });
    }

    @Test
    void publishesModelUsageRecordedWithTraceparentAfterCompletion() {
        InvokeModelCommand command = command("2+2?");

        ModelInvocation invocation =
                service.invokeModel(new IdempotencyKey("key-1"), command, Optional.of(TRACEPARENT));

        assertThat(publisher.published()).singleElement().satisfies(published -> {
            ModelUsageRecorded event = published.event();
            assertThat(event.invocationId()).isEqualTo(invocation.id());
            assertThat(event.runId()).isEqualTo(command.runId());
            assertThat(event.reservationId()).isEqualTo(command.reservationId());
            assertThat(event.workspaceId()).isEqualTo(command.workspaceId());
            assertThat(event.requestModel()).isEqualTo(new ModelAlias("aiops-chat-small"));
            assertThat(event.responseModel()).isEqualTo("qwen2.5:1.5b");
            assertThat(event.usage()).isEqualTo(FixedModelProvider.DEFAULT_COMPLETION.usage());
            assertThat(event.occurredAt()).isEqualTo(invocation.completedAt());
            assertThat(published.traceparent()).contains(TRACEPARENT);
        });
    }

    @Test
    void doesNotPublishWhenProviderTimesOut() {
        provider.failWith(new ModelProviderFailedException(ProviderFailure.TIMED_OUT, "upstream request timed out"));

        assertThatThrownBy(() -> service.invokeModel(new IdempotencyKey("key-1"), command("2+2?"), Optional.empty()))
                .isInstanceOf(ModelProviderFailedException.class);
        assertThat(publisher.published()).isEmpty();
    }

    @Test
    void doesNotPublishWhenModelIsNotFound() {
        provider.failWith(new ModelNotFoundException(new ModelAlias("aiops-chat-small")));

        assertThatThrownBy(() -> service.invokeModel(new IdempotencyKey("key-1"), command("2+2?"), Optional.empty()))
                .isInstanceOf(ModelNotFoundException.class);
        assertThat(publisher.published()).isEmpty();
    }

    @Test
    void replaysFirstResultForSameKeyAndBodyWithoutSecondProviderCall() {
        InvokeModelCommand command = command("2+2?");
        ModelInvocation first = service.invokeModel(new IdempotencyKey("key-1"), command, Optional.empty());

        ModelInvocation second = service.invokeModel(new IdempotencyKey("key-1"), command, Optional.of(TRACEPARENT));

        assertThat(second).isEqualTo(first);
        assertThat(provider.calls()).hasSize(1);
        assertThat(publisher.published()).hasSize(1);
    }

    @Test
    void rejectsSameKeyWithDifferentBody() {
        service.invokeModel(new IdempotencyKey("key-1"), command("2+2?"), Optional.empty());

        assertThatThrownBy(() -> service.invokeModel(new IdempotencyKey("key-1"), command("3+3?"), Optional.empty()))
                .isInstanceOf(IdempotencyKeyReusedException.class);
        assertThat(provider.calls()).hasSize(1);
    }

    @Test
    void allowsRetryWithSameKeyAfterFailure() {
        InvokeModelCommand command = command("2+2?");
        provider.failWith(new ModelProviderFailedException(ProviderFailure.UNAVAILABLE, "upstream connection failed"));
        assertThatThrownBy(() -> service.invokeModel(new IdempotencyKey("key-1"), command, Optional.empty()))
                .isInstanceOf(ModelProviderFailedException.class);

        provider.respondWith(FixedModelProvider.DEFAULT_COMPLETION);
        ModelInvocation invocation = service.invokeModel(new IdempotencyKey("key-1"), command, Optional.empty());

        assertThat(invocation.status()).isEqualTo(InvocationStatus.COMPLETED);
        assertThat(provider.calls()).hasSize(2);
    }
}
