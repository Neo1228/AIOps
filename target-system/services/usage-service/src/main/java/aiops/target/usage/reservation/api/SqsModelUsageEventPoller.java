package aiops.target.usage.reservation.api;

import aiops.target.shared.telemetry.MessageTraceContext;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.opentelemetry.api.OpenTelemetry;
import io.opentelemetry.api.trace.Tracer;
import java.time.Duration;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.SmartLifecycle;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.Message;
import software.amazon.awssdk.services.sqs.model.MessageSystemAttributeName;
import software.amazon.awssdk.services.sqs.model.QueueDoesNotExistException;
import software.amazon.awssdk.services.sqs.model.ReceiveMessageResponse;

/**
 * SQS {@code model-usage-events} long polling 소비자. 전용 스레드 1개, 애플리케이션 시작·종료와 함께 시작·정지 (ADR-0010).
 *
 * <p>정지: 새 수신 중단, 진행 중 수신(최대 wait time)과 수신 완료 메시지 처리 완료 후 종료. 확인(ack) = {@code DeleteMessage}.
 * 수신·큐 URL 조회 실패: 경고 로그 후 {@code retryBackoff} 대기, 재시도 (시작 시 큐 부재여도 애플리케이션 기동 유지).
 *
 * <p>지표 {@code messaging.client.consumed.messages}: 수신 메시지 수 (재전달 포함). span: 메시지별 {@code process {queue}}, 부모 = 메시지 속성
 * {@code traceparent} ({@link SqsConsumerTracing}).
 */
public final class SqsModelUsageEventPoller implements SmartLifecycle {

    static final String CONSUMED_MESSAGES = "messaging.client.consumed.messages";

    private static final Logger log = LoggerFactory.getLogger(SqsModelUsageEventPoller.class);
    private static final int MAX_WAIT_TIME_SECONDS = 20;
    private static final int MAX_MESSAGES = 10;
    private static final Duration STOP_GRACE = Duration.ofSeconds(5);

    /**
     * @param waitTime 수신 1회 long polling 대기 (0~20s, 초 단위)
     * @param maxMessages 수신 1회 최대 메시지 수 (1~10)
     * @param retryBackoff 수신 실패 후 재시도 대기
     * @param autoStartup 애플리케이션 시작 시 자동 시작 여부
     */
    public record Settings(Duration waitTime, int maxMessages, Duration retryBackoff, boolean autoStartup) {

        public Settings {
            Objects.requireNonNull(waitTime, "waitTime must not be null");
            Objects.requireNonNull(retryBackoff, "retryBackoff must not be null");
            if (waitTime.isNegative() || waitTime.toSeconds() > MAX_WAIT_TIME_SECONDS) {
                throw new IllegalArgumentException("waitTime must be 0..20s: " + waitTime);
            }
            if (maxMessages < 1 || maxMessages > MAX_MESSAGES) {
                throw new IllegalArgumentException("maxMessages must be 1..10: " + maxMessages);
            }
            if (retryBackoff.isNegative()) {
                throw new IllegalArgumentException("retryBackoff must not be negative: " + retryBackoff);
            }
        }
    }

    private final SqsClient sqs;
    private final String queueName;
    private final ModelUsageEventListener listener;
    private final Settings settings;
    private final Counter consumed;
    private final SqsConsumerTracing tracing;
    private final Object monitor = new Object();
    private volatile boolean running;
    /** 현재 작업 스레드. 정지·재시작 시 교체 → 이전 스레드는 자기 참조 불일치로 루프 종료 (작업 스레드 중복 방지). */
    private volatile Thread worker;

    private String queueUrl;

    /** 관측 미적용 생성 (span 미기록). */
    public SqsModelUsageEventPoller(
            SqsClient sqs,
            String queueName,
            ModelUsageEventListener listener,
            Settings settings,
            MeterRegistry meterRegistry) {
        this(
                sqs,
                queueName,
                listener,
                settings,
                meterRegistry,
                OpenTelemetry.noop().getTracer("noop"));
    }

    /** @param tracer 메시지별 {@code process {queue}} span 생성 (ADR-0011) */
    public SqsModelUsageEventPoller(
            SqsClient sqs,
            String queueName,
            ModelUsageEventListener listener,
            Settings settings,
            MeterRegistry meterRegistry,
            Tracer tracer) {
        this.sqs = Objects.requireNonNull(sqs, "sqs must not be null");
        this.queueName = Objects.requireNonNull(queueName, "queueName must not be null");
        this.listener = Objects.requireNonNull(listener, "listener must not be null");
        this.settings = Objects.requireNonNull(settings, "settings must not be null");
        this.consumed = Counter.builder(CONSUMED_MESSAGES)
                .description("SQS 수신 메시지 수 (재전달 포함)")
                .tag("messaging.system.name", "aws.sqs")
                .tag("messaging.operation.name", "receive")
                .tag("messaging.destination.name", queueName)
                .register(meterRegistry);
        this.tracing = new SqsConsumerTracing(tracer, queueName);
    }

    @Override
    public void start() {
        synchronized (monitor) {
            if (running) {
                return;
            }
            running = true;
            worker = new Thread(this::pollLoop, "usage-event-poller");
            worker.setDaemon(true); // 정지는 stop() 경유. 컨텍스트 종료 누락 시 JVM 종료 차단 방지
            worker.start();
        }
        log.atInfo()
                .setMessage("usage event poller started: {}")
                .addArgument(queueName)
                .addKeyValue("event", "usage_event_poller_started")
                .addKeyValue("messaging.destination.name", queueName)
                .log();
    }

    /** 정지 신호 후 작업 스레드 종료 대기 (상한: wait time + 5s). */
    @Override
    public void stop() {
        Thread current;
        synchronized (monitor) {
            if (!running) {
                return;
            }
            running = false;
            current = worker;
            worker = null;
            monitor.notifyAll(); // 재시도 대기 즉시 해제
        }
        try {
            current.join(settings.waitTime().plus(STOP_GRACE).toMillis());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        log.atInfo()
                .setMessage("usage event poller stopped: {} (worker alive: {})")
                .addArgument(queueName)
                .addArgument(current.isAlive())
                .addKeyValue("event", "usage_event_poller_stopped")
                .addKeyValue("messaging.destination.name", queueName)
                .log();
    }

    @Override
    public boolean isRunning() {
        return running;
    }

    @Override
    public boolean isAutoStartup() {
        return settings.autoStartup();
    }

    private void pollLoop() {
        while (isCurrentWorker()) {
            try {
                pollOnce();
            } catch (RuntimeException e) {
                if (e instanceof QueueDoesNotExistException) {
                    queueUrl = null;
                }
                log.atWarn()
                        .setMessage("usage event receive failed: {} ({})")
                        .addArgument(queueName)
                        .addArgument(e.toString())
                        .addKeyValue("event", "usage_event_receive_failed")
                        .addKeyValue("messaging.destination.name", queueName)
                        .addKeyValue("exception", e.toString())
                        .log();
                pauseBeforeRetry();
            }
        }
    }

    /** 수신 1회와 수신 메시지 전부 처리. 정지 신호 뒤에도 이미 수신한 메시지는 처리 (재전달 지연 회피). */
    private void pollOnce() {
        String url = queueUrl();
        ReceiveMessageResponse response = sqs.receiveMessage(r -> r.queueUrl(url)
                .maxNumberOfMessages(settings.maxMessages())
                .waitTimeSeconds((int) settings.waitTime().toSeconds())
                .messageSystemAttributeNames(MessageSystemAttributeName.APPROXIMATE_RECEIVE_COUNT)
                .messageAttributeNames(MessageTraceContext.TRACEPARENT));
        for (Message received : response.messages()) {
            consumed.increment();
            tracing.process(received, () -> handle(url, received));
        }
    }

    private MessageDisposition handle(String url, Message received) {
        MessageDisposition disposition =
                listener.onMessage(received.messageId(), received.body(), receiveCount(received));
        if (disposition == MessageDisposition.ACKNOWLEDGE) {
            acknowledge(url, received);
        }
        return disposition;
    }

    private void acknowledge(String url, Message received) {
        try {
            sqs.deleteMessage(r -> r.queueUrl(url).receiptHandle(received.receiptHandle()));
        } catch (RuntimeException e) {
            // 삭제 실패: 재전달 시 event_id 중복으로 변경 없이 확인
            log.atWarn()
                    .setMessage("usage event delete failed: message_id={} ({})")
                    .addArgument(received.messageId())
                    .addArgument(e.toString())
                    .addKeyValue("event", "usage_event_delete_failed")
                    .addKeyValue("messaging.message.id", received.messageId())
                    .addKeyValue("messaging.destination.name", queueName)
                    .addKeyValue("exception", e.toString())
                    .log();
        }
    }

    private String queueUrl() {
        if (queueUrl == null) {
            queueUrl = sqs.getQueueUrl(r -> r.queueName(queueName)).queueUrl();
        }
        return queueUrl;
    }

    private boolean isCurrentWorker() {
        return running && worker == Thread.currentThread();
    }

    private void pauseBeforeRetry() {
        synchronized (monitor) {
            if (!isCurrentWorker()) {
                return;
            }
            try {
                monitor.wait(Math.max(1, settings.retryBackoff().toMillis()));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt(); // 대기 중 인터럽트: 이 작업 스레드만 종료
                if (worker == Thread.currentThread()) {
                    running = false;
                }
            }
        }
    }

    private static int receiveCount(Message received) {
        String value = received.attributes().get(MessageSystemAttributeName.APPROXIMATE_RECEIVE_COUNT);
        try {
            return value == null ? 0 : Integer.parseInt(value);
        } catch (NumberFormatException e) {
            return 0;
        }
    }
}
