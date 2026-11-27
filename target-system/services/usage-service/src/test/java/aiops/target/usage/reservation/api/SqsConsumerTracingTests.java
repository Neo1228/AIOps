package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;

import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.sdk.testing.junit5.OpenTelemetryExtension;
import io.opentelemetry.sdk.trace.data.SpanData;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.RegisterExtension;
import software.amazon.awssdk.services.sqs.model.Message;
import software.amazon.awssdk.services.sqs.model.MessageAttributeValue;

class SqsConsumerTracingTests {

    @RegisterExtension
    static final OpenTelemetryExtension otel = OpenTelemetryExtension.create();

    private static final String TRACE_ID = "0af7651916cd43dd8448eb211c80319c";
    private static final String PRODUCER_SPAN_ID = "b7ad6b7169203331";

    private final SqsConsumerTracing tracing =
            new SqsConsumerTracing(otel.getOpenTelemetry().getTracer("test"), "model-usage-events");

    private static Message message(Map<String, MessageAttributeValue> attributes) {
        return Message.builder()
                .messageId("message-1")
                .body("{}")
                .messageAttributes(attributes)
                .build();
    }

    private static MessageAttributeValue string(String value) {
        return MessageAttributeValue.builder()
                .dataType("String")
                .stringValue(value)
                .build();
    }

    private SpanData processSpan() {
        return otel.getSpans().stream()
                .filter(span -> span.getName().equals("process model-usage-events"))
                .findFirst()
                .orElseThrow();
    }

    @Test
    void processSpanRestoresParentFromTraceparentAttribute() {
        AtomicReference<String> currentTraceId = new AtomicReference<>();
        Message message = message(Map.of("traceparent", string("00-" + TRACE_ID + "-" + PRODUCER_SPAN_ID + "-01")));

        MessageDisposition disposition = tracing.process(message, () -> {
            currentTraceId.set(Span.current().getSpanContext().getTraceId());
            return MessageDisposition.ACKNOWLEDGE;
        });

        assertThat(disposition).isEqualTo(MessageDisposition.ACKNOWLEDGE);
        SpanData span = processSpan();
        assertThat(span.getKind()).isEqualTo(SpanKind.CONSUMER);
        assertThat(span.getTraceId()).isEqualTo(TRACE_ID);
        assertThat(span.getParentSpanId()).isEqualTo(PRODUCER_SPAN_ID);
        assertThat(span.getParentSpanContext().isRemote()).isTrue();
        assertThat(span.getStatus().getStatusCode()).isEqualTo(StatusCode.UNSET);
        assertThat(span.getAttributes().get(AttributeKey.stringKey("messaging.message.id")))
                .isEqualTo("message-1");
        assertThat(currentTraceId).hasValue(TRACE_ID);
    }

    @Test
    void missingTraceparentStartsNewTrace() {
        tracing.process(message(Map.of()), () -> MessageDisposition.ACKNOWLEDGE);

        SpanData span = processSpan();
        assertThat(span.getParentSpanContext().isValid()).isFalse();
        assertThat(span.getTraceId()).isNotEqualTo(TRACE_ID);
    }

    @Test
    void retainedMessageMarksSpanAsError() {
        tracing.process(
                message(Map.of("traceparent", string("00-" + TRACE_ID + "-" + PRODUCER_SPAN_ID + "-01"))),
                () -> MessageDisposition.RETAIN);

        assertThat(processSpan().getStatus().getStatusCode()).isEqualTo(StatusCode.ERROR);
    }
}
