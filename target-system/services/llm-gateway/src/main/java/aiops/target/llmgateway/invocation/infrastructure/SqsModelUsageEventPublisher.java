package aiops.target.llmgateway.invocation.infrastructure;

import aiops.target.llmgateway.invocation.domain.ModelUsageEventPublisher;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import aiops.target.shared.web.StandardHeaders;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import software.amazon.awssdk.core.exception.ApiCallAttemptTimeoutException;
import software.amazon.awssdk.core.exception.ApiCallTimeoutException;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.MessageAttributeValue;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import tools.jackson.databind.json.JsonMapper;

/**
 * {@link ModelUsageRecorded}의 SQS 직접 발행 (Phase 0). 메시지 속성 {@code traceparent}로 trace context 전파.
 *
 * <p>발행 실패: 예외 미전파, 경고 로그 {@code model_usage_event_publish_failed}와 지표
 * {@code messaging.client.sent.messages{error.type}} 기록. 실패 이벤트는 유실 (Outbox 대응은 Phase 5).
 *
 * <p>지표 태그 {@code error.type}: 성공 시 빈 값 (Prometheus에서 레이블 부재와 동일), 실패 시 오류 코드.
 */
public final class SqsModelUsageEventPublisher implements ModelUsageEventPublisher {

    static final String SENT_MESSAGES = "messaging.client.sent.messages";

    private static final Logger log = LoggerFactory.getLogger(SqsModelUsageEventPublisher.class);
    private static final String UPSTREAM_TIMEOUT = "UPSTREAM_TIMEOUT";
    private static final String UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE";

    private final SqsClient sqs;
    private final String queueName;
    private final JsonMapper jsonMapper = JsonMapper.builder().build();
    private final Counter sent;
    private final Counter timedOut;
    private final Counter unavailable;
    private volatile String queueUrl;

    public SqsModelUsageEventPublisher(SqsClient sqs, String queueName, MeterRegistry meterRegistry) {
        this.sqs = Objects.requireNonNull(sqs, "sqs must not be null");
        this.queueName = Objects.requireNonNull(queueName, "queueName must not be null");
        this.sent = sentMessages(meterRegistry, queueName, "");
        this.timedOut = sentMessages(meterRegistry, queueName, UPSTREAM_TIMEOUT);
        this.unavailable = sentMessages(meterRegistry, queueName, UPSTREAM_UNAVAILABLE);
    }

    @Override
    public void publish(ModelUsageRecorded event, Optional<Traceparent> traceparent) {
        try {
            SendMessageRequest.Builder request = SendMessageRequest.builder()
                    .queueUrl(queueUrl())
                    .messageBody(jsonMapper.writeValueAsString(ModelUsageRecordedMessage.from(event)));
            traceparent.ifPresent(value -> request.messageAttributes(Map.of(
                    StandardHeaders.TRACEPARENT,
                    MessageAttributeValue.builder()
                            .dataType("String")
                            .stringValue(value.value())
                            .build())));
            sqs.sendMessage(request.build());
            sent.increment();
        } catch (RuntimeException e) {
            String errorType = errorTypeOf(e);
            (UPSTREAM_TIMEOUT.equals(errorType) ? timedOut : unavailable).increment();
            log.atWarn()
                    .setMessage("model usage event publish failed: event_id={} error_code={} exception={}")
                    .addArgument(event.eventId())
                    .addArgument(errorType)
                    .addArgument(e.toString())
                    .addKeyValue("event", "model_usage_event_publish_failed")
                    .addKeyValue("event_id", event.eventId())
                    .addKeyValue("invocation_id", event.invocationId())
                    .addKeyValue("run_id", event.runId())
                    .addKeyValue("workspace_id", event.workspaceId())
                    .addKeyValue("error_code", errorType)
                    .addKeyValue("messaging.destination.name", queueName)
                    .addKeyValue("exception", e.toString())
                    .log();
        }
    }

    /**
     * 큐 URL 사전 해석 (시작 시 호출). 첫 발행의 추가 왕복 제거 → 발행 1회 = SendMessage 1회. 실패 시 경고 로그, 첫 발행 때 재시도.
     */
    public void resolveQueueUrl() {
        try {
            queueUrl();
        } catch (RuntimeException e) {
            log.atWarn()
                    .setMessage("sqs queue url resolution failed: {} ({})")
                    .addArgument(queueName)
                    .addArgument(e.toString())
                    .addKeyValue("event", "sqs_queue_url_resolution_failed")
                    .addKeyValue("messaging.destination.name", queueName)
                    .log();
        }
    }

    private String queueUrl() {
        String url = queueUrl;
        if (url == null) {
            url = sqs.getQueueUrl(r -> r.queueName(queueName)).queueUrl();
            queueUrl = url;
        }
        return url;
    }

    private static String errorTypeOf(RuntimeException e) {
        return e instanceof ApiCallTimeoutException || e instanceof ApiCallAttemptTimeoutException
                ? UPSTREAM_TIMEOUT
                : UPSTREAM_UNAVAILABLE;
    }

    private static Counter sentMessages(MeterRegistry registry, String queueName, String errorType) {
        return Counter.builder(SENT_MESSAGES)
                .description("SQS 발행 메시지 수. error.type 빈 값 = 성공")
                .tag("messaging.system.name", "aws.sqs")
                .tag("messaging.operation.name", "send")
                .tag("messaging.destination.name", queueName)
                .tag("error.type", errorType)
                .register(registry);
    }
}
