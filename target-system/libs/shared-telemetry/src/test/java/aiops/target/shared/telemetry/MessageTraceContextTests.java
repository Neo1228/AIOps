package aiops.target.shared.telemetry;

import static org.assertj.core.api.Assertions.assertThat;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Context;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class MessageTraceContextTests {

    private final SdkTracerProvider tracerProvider = SdkTracerProvider.builder()
            .addSpanProcessor(SimpleSpanProcessor.create(InMemorySpanExporter.create()))
            .build();
    private final Tracer tracer = tracerProvider.get("test");

    @AfterEach
    void close() {
        tracerProvider.close();
    }

    @Test
    void traceparentRoundTripRestoresParentSpanContext() {
        Span producer = tracer.spanBuilder("send model-usage-events").startSpan();
        try {
            Optional<String> traceparent =
                    MessageTraceContext.traceparent(Context.current().with(producer));

            assertThat(traceparent)
                    .hasValueSatisfying(value -> assertThat(value)
                            .startsWith("00-" + producer.getSpanContext().getTraceId() + "-"
                                    + producer.getSpanContext().getSpanId() + "-"));
            SpanContext restored =
                    Span.fromContext(MessageTraceContext.extract(traceparent)).getSpanContext();
            assertThat(restored.getTraceId())
                    .isEqualTo(producer.getSpanContext().getTraceId());
            assertThat(restored.getSpanId()).isEqualTo(producer.getSpanContext().getSpanId());
            assertThat(restored.isRemote()).isTrue();
        } finally {
            producer.end();
        }
    }

    @Test
    void noTraceparentWithoutValidSpan() {
        assertThat(MessageTraceContext.traceparent(Context.root())).isEmpty();
    }

    @Test
    void missingOrMalformedTraceparentYieldsRootContext() {
        assertThat(Span.fromContext(MessageTraceContext.extract(Optional.empty()))
                        .getSpanContext()
                        .isValid())
                .isFalse();
        assertThat(Span.fromContext(MessageTraceContext.extract(Optional.of("not-a-traceparent")))
                        .getSpanContext()
                        .isValid())
                .isFalse();
    }
}
