package aiops.target.usage.reservation.api;

import aiops.target.shared.telemetry.MessageTraceContext;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Scope;
import java.util.Objects;
import java.util.Optional;
import java.util.function.Supplier;
import software.amazon.awssdk.services.sqs.model.Message;
import software.amazon.awssdk.services.sqs.model.MessageAttributeValue;

/**
 * SQS 메시지 1건 처리 span {@code process {queue}} (CONSUMER). 부모 = 메시지 속성 {@code traceparent}(발행 span) → 발행·소비가 한
 * trace로 연결 (design-conventions §7.1, ADR-0011). 속성 부재·형식 오류 시 새 trace 시작.
 *
 * <p>처리 결과 {@link MessageDisposition#RETAIN}(미확인, 재전달 대상) → span 상태 ERROR.
 */
final class SqsConsumerTracing {

    static final AttributeKey<String> MESSAGING_SYSTEM_NAME = AttributeKey.stringKey("messaging.system.name");
    static final AttributeKey<String> MESSAGING_OPERATION_NAME = AttributeKey.stringKey("messaging.operation.name");
    static final AttributeKey<String> MESSAGING_OPERATION_TYPE = AttributeKey.stringKey("messaging.operation.type");
    static final AttributeKey<String> MESSAGING_DESTINATION_NAME = AttributeKey.stringKey("messaging.destination.name");
    static final AttributeKey<String> MESSAGING_MESSAGE_ID = AttributeKey.stringKey("messaging.message.id");

    private final Tracer tracer;
    private final String queueName;

    SqsConsumerTracing(Tracer tracer, String queueName) {
        this.tracer = Objects.requireNonNull(tracer, "tracer must not be null");
        this.queueName = Objects.requireNonNull(queueName, "queueName must not be null");
    }

    /** 메시지 처리({@code handling})를 process span 안에서 실행. 처리 결과 그대로 반환. */
    MessageDisposition process(Message message, Supplier<MessageDisposition> handling) {
        Span span = tracer.spanBuilder("process " + queueName)
                .setSpanKind(SpanKind.CONSUMER)
                .setParent(MessageTraceContext.extract(traceparent(message)))
                .setAttribute(MESSAGING_SYSTEM_NAME, "aws.sqs")
                .setAttribute(MESSAGING_OPERATION_NAME, "process")
                .setAttribute(MESSAGING_OPERATION_TYPE, "process")
                .setAttribute(MESSAGING_DESTINATION_NAME, queueName)
                .setAttribute(MESSAGING_MESSAGE_ID, message.messageId())
                .startSpan();
        Scope scope = span.makeCurrent();
        try {
            MessageDisposition disposition = handling.get();
            if (disposition == MessageDisposition.RETAIN) {
                span.setStatus(StatusCode.ERROR, "message retained for redelivery");
            }
            return disposition;
        } catch (RuntimeException e) {
            span.setStatus(StatusCode.ERROR, e.getClass().getName());
            throw e;
        } finally {
            scope.close();
            span.end();
        }
    }

    private static Optional<String> traceparent(Message message) {
        return Optional.ofNullable(message.messageAttributes().get(MessageTraceContext.TRACEPARENT))
                .map(MessageAttributeValue::stringValue);
    }
}
