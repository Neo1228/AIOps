package aiops.target.shared.telemetry;

import static org.assertj.core.api.Assertions.assertThat;

import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

class CurrentTraceTests {

    private final SdkTracerProvider tracerProvider = SdkTracerProvider.builder()
            .addSpanProcessor(SimpleSpanProcessor.create(InMemorySpanExporter.create()))
            .build();
    private final Tracer tracer = tracerProvider.get("test");

    @AfterEach
    void close() {
        tracerProvider.close();
    }

    @Test
    void returnsTraceIdOfCurrentSpan() {
        Span span = tracer.spanBuilder("test").startSpan();
        Scope scope = span.makeCurrent();
        try {
            assertThat(CurrentTrace.traceId()).contains(span.getSpanContext().getTraceId());
            assertThat(CurrentTrace.traceIdOrNull()).hasSize(32).matches("[0-9a-f]{32}");
        } finally {
            scope.close();
            span.end();
        }
    }

    @Test
    void returnsEmptyWithoutCurrentSpan() {
        assertThat(CurrentTrace.traceId()).isEmpty();
        assertThat(CurrentTrace.traceIdOrNull()).isNull();
    }
}
