package aiops.target.usage.reservation.api;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.atomic.AtomicReference;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.GetQueueAttributesRequest;
import software.amazon.awssdk.services.sqs.model.GetQueueAttributesResponse;
import software.amazon.awssdk.services.sqs.model.QueueAttributeName;

/**
 * SQS 큐 적체 지표 표본 추출기 (ADR-0067). 주기 호출 {@link #sample()}이 {@code GetQueueAttributes}로 큐별 메시지 수를 읽어 gauge에 반영한다.
 *
 * <p>지표 {@code aiops.sqs.queue.messages} (Prometheus {@code aiops_sqs_queue_messages}): 태그 {@code
 * messaging.destination.name}(큐 이름), {@code state} = {@code visible}({@code ApproximateNumberOfMessages}), {@code
 * in_flight}({@code ApproximateNumberOfMessagesNotVisible}), {@code delayed}({@code
 * ApproximateNumberOfMessagesDelayed}). 값은 SQS 정의상 근사치.
 *
 * <p>조회 실패(timeout·큐 부재·권한): 경고 로그 후 해당 큐 gauge를 NaN으로 두어 "측정 불가"와 "0건"을 구분. 호출마다 {@code callTimeout} 상한, 예외는 호출자
 * 밖으로 전파하지 않는다 (스케줄 작업 유지).
 */
public final class SqsQueueDepthSampler {

    static final String METRIC = "aiops.sqs.queue.messages";

    private static final Logger log = LoggerFactory.getLogger(SqsQueueDepthSampler.class);

    private static final Map<String, QueueAttributeName> STATES = Map.of(
            "visible", QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES,
            "in_flight", QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES_NOT_VISIBLE,
            "delayed", QueueAttributeName.APPROXIMATE_NUMBER_OF_MESSAGES_DELAYED);

    private final SqsClient sqs;
    private final Duration callTimeout;
    private final Map<String, QueueDepth> queues = new LinkedHashMap<>();

    /** 큐 하나의 gauge 값 3종과 큐 URL 캐시. */
    private static final class QueueDepth {
        final Map<String, AtomicReference<Double>> values = new LinkedHashMap<>();
        volatile String queueUrl;
    }

    /**
     * @param queueNames 적체를 읽을 큐 이름 (소비 큐, DLQ). 생성 시 gauge를 미리 등록해 첫 표본 전에도 시계열 존재
     * @param callTimeout SQS 호출 1회 상한 (재시도 포함)
     */
    public SqsQueueDepthSampler(
            SqsClient sqs, List<String> queueNames, Duration callTimeout, MeterRegistry meterRegistry) {
        this.sqs = Objects.requireNonNull(sqs, "sqs must not be null");
        this.callTimeout = Objects.requireNonNull(callTimeout, "callTimeout must not be null");
        Objects.requireNonNull(meterRegistry, "meterRegistry must not be null");
        for (String queueName : queueNames) {
            QueueDepth depth = new QueueDepth();
            for (String state : STATES.keySet()) {
                AtomicReference<Double> value = new AtomicReference<>(Double.NaN);
                depth.values.put(state, value);
                Gauge.builder(METRIC, value, ref -> ref.get())
                        .description("SQS 큐 메시지 수 (GetQueueAttributes 근사치, 조회 실패 = NaN)")
                        .baseUnit("messages")
                        .tag("messaging.system.name", "aws.sqs")
                        .tag("messaging.destination.name", queueName)
                        .tag("state", state)
                        .register(meterRegistry);
            }
            queues.put(queueName, depth);
        }
    }

    /** 모든 큐 1회 조회. 큐 하나의 실패가 다른 큐 조회를 막지 않는다. */
    public void sample() {
        queues.forEach(this::sampleQueue);
    }

    private void sampleQueue(String queueName, QueueDepth depth) {
        try {
            if (depth.queueUrl == null) {
                depth.queueUrl = sqs.getQueueUrl(
                                r -> r.queueName(queueName).overrideConfiguration(c -> c.apiCallTimeout(callTimeout)))
                        .queueUrl();
            }
            GetQueueAttributesResponse response = sqs.getQueueAttributes(GetQueueAttributesRequest.builder()
                    .queueUrl(depth.queueUrl)
                    .attributeNames(STATES.values())
                    .overrideConfiguration(c -> c.apiCallTimeout(callTimeout))
                    .build());
            STATES.forEach((state, attribute) -> {
                String raw = response.attributes().get(attribute);
                depth.values.get(state).set(raw == null ? Double.NaN : Double.parseDouble(raw));
            });
        } catch (RuntimeException failure) {
            depth.queueUrl = null; // 큐 재생성 시 URL 재조회
            depth.values.values().forEach(value -> value.set(Double.NaN));
            log.atWarn()
                    .setMessage("sqs queue depth sample failed: {}")
                    .addArgument(queueName)
                    .addKeyValue("event", "sqs_queue_depth_sample_failed")
                    .addKeyValue("messaging.destination.name", queueName)
                    .addKeyValue("error.type", failure.getClass().getSimpleName())
                    .log();
        }
    }
}
