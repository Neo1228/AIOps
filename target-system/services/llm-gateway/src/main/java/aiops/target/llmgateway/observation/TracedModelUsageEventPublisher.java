package aiops.target.llmgateway.observation;

import aiops.target.llmgateway.invocation.domain.ModelUsageEventPublisher;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.shared.telemetry.MessageTraceContext;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.Scope;
import java.util.Objects;
import java.util.Optional;

/**
 * SQS 발행 span {@code send {queue}} (PRODUCER). 메시지 속성 {@code traceparent} = 이 span → 소비 측 {@code process {queue}} span의
 * 부모 (design-conventions §7.1, ADR-0011).
 *
 * <p>수신 traceparent(호출자 span) 대신 발행 span을 전달: 소비 span이 발행 지점에 연결. 계측 에이전트 부재(유효 span 없음) 시 수신 값 그대로
 * 전달.
 */
public final class TracedModelUsageEventPublisher implements ModelUsageEventPublisher {

    static final AttributeKey<String> MESSAGING_SYSTEM_NAME = AttributeKey.stringKey("messaging.system.name");
    static final AttributeKey<String> MESSAGING_OPERATION_NAME = AttributeKey.stringKey("messaging.operation.name");
    static final AttributeKey<String> MESSAGING_OPERATION_TYPE = AttributeKey.stringKey("messaging.operation.type");
    static final AttributeKey<String> MESSAGING_DESTINATION_NAME = AttributeKey.stringKey("messaging.destination.name");
    static final AttributeKey<String> EVENT_ID = AttributeKey.stringKey("aiops.event.id");

    private final ModelUsageEventPublisher delegate;
    private final String queueName;
    private final Tracer tracer;

    public TracedModelUsageEventPublisher(ModelUsageEventPublisher delegate, String queueName, Tracer tracer) {
        this.delegate = Objects.requireNonNull(delegate, "delegate must not be null");
        this.queueName = Objects.requireNonNull(queueName, "queueName must not be null");
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
    }

    @Override
    public void publish(ModelUsageRecorded event, Optional<Traceparent> traceparent) {
        Span span = tracer.spanBuilder("send " + queueName)
                .setSpanKind(SpanKind.PRODUCER)
                .setAttribute(MESSAGING_SYSTEM_NAME, "aws.sqs")
                .setAttribute(MESSAGING_OPERATION_NAME, "send")
                .setAttribute(MESSAGING_OPERATION_TYPE, "send")
                .setAttribute(MESSAGING_DESTINATION_NAME, queueName)
                .setAttribute(EVENT_ID, event.eventId().toString())
                .startSpan();
        Scope scope = span.makeCurrent();
        try {
            Optional<Traceparent> own =
                    MessageTraceContext.traceparent(Context.current()).map(Traceparent::new);
            delegate.publish(event, own.isPresent() ? own : traceparent);
        } finally {
            scope.close();
            span.end();
        }
    }
}
