package aiops.target.llmgateway.observation;

import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.llmgateway.invocation.domain.AgentRunId;
import aiops.target.llmgateway.invocation.domain.ModelAlias;
import aiops.target.llmgateway.invocation.domain.ModelInvocationId;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.ReservationId;
import aiops.target.llmgateway.invocation.domain.TokenUsage;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.llmgateway.invocation.domain.WorkspaceId;
import aiops.target.llmgateway.invocation.infrastructure.RecordingModelUsageEventPublisher;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.context.Scope;
import io.opentelemetry.sdk.testing.junit5.OpenTelemetryExtension;
import io.opentelemetry.sdk.trace.data.SpanData;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;

class TracedModelUsageEventPublisherTests {

    @RegisterExtension
    static final OpenTelemetryExtension otel = OpenTelemetryExtension.create();

    private static final Traceparent CALLER =
            new Traceparent("00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01");

    private final RecordingModelUsageEventPublisher delegate = new RecordingModelUsageEventPublisher();
    private final TracedModelUsageEventPublisher publisher = new TracedModelUsageEventPublisher(
            delegate, "model-usage-events", otel.getOpenTelemetry().getTracer("test"));
    private final ModelUsageRecorded event = new ModelUsageRecorded(
            UUID.randomUUID(),
            Instant.parse("2026-11-27T10:00:01.234Z"),
            new ModelInvocationId(UUID.randomUUID()),
            new AgentRunId(UUID.randomUUID()),
            new ReservationId(UUID.randomUUID()),
            new WorkspaceId(UUID.randomUUID()),
            new ModelAlias("aiops-chat-small"),
            "aiops-chat-small",
            new TokenUsage(21, 2));

    @Test
    void sendSpanIsChildOfCurrentSpanAndBecomesMessageTraceparent() {
        Span server = otel.getOpenTelemetry()
                .getTracer("test")
                .spanBuilder("POST /v1/model-invocations")
                .startSpan();
        Scope scope = server.makeCurrent();
        try {
            publisher.publish(event, Optional.of(CALLER));
        } finally {
            scope.close();
            server.end();
        }

        SpanData send = otel.getSpans().stream()
                .filter(span -> span.getName().equals("send model-usage-events"))
                .findFirst()
                .orElseThrow();
        assertThat(send.getKind()).isEqualTo(SpanKind.PRODUCER);
        assertThat(send.getParentSpanId()).isEqualTo(server.getSpanContext().getSpanId());
        assertThat(send.getAttributes().get(AttributeKey.stringKey("messaging.destination.name")))
                .isEqualTo("model-usage-events");
        assertThat(send.getAttributes().get(AttributeKey.stringKey("aiops.event.id")))
                .isEqualTo(event.eventId().toString());
        assertThat(delegate.published())
                .singleElement()
                .satisfies(published -> assertThat(published.traceparent())
                        .hasValueSatisfying(value -> assertThat(value.value())
                                .startsWith("00-" + send.getTraceId() + "-" + send.getSpanId() + "-")));
    }

    @Test
    void withoutTracingKeepsReceivedTraceparent() {
        TracedModelUsageEventPublisher untraced = new TracedModelUsageEventPublisher(
                delegate,
                "model-usage-events",
                io.opentelemetry.api.OpenTelemetry.noop().getTracer("noop"));

        untraced.publish(event, Optional.of(CALLER));

        assertThat(delegate.published())
                .singleElement()
                .satisfies(published -> assertThat(published.traceparent()).contains(CALLER));
    }
}
