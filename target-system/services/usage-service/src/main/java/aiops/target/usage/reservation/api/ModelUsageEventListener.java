package aiops.target.usage.reservation.api;

import aiops.target.usage.reservation.application.ModelUsageMismatchException;
import aiops.target.usage.reservation.application.ModelUsageService;
import aiops.target.usage.reservation.application.UsageRecordingResult;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Duration;
import java.util.Map;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.json.JsonMapper;

/**
 * {@code ModelUsageRecorded} 메시지 1건 처리: 본문 검사 → 사용량 반영 → 확인(ack) 여부 판정 (ADR-0010).
 *
 * <p>처리 완료·중복은 {@link MessageDisposition#ACKNOWLEDGE}. 계약 위반·예약 불일치·미등록 예약·저장 실패는
 * {@link MessageDisposition#RETAIN}: 큐의 maxReceiveCount(5) 초과 시 DLQ 이동.
 *
 * <p>지표: {@code messaging.process.duration{error.type}} (실패 건수 = error.type 값 있는 count), 중복 전달
 * {@code aiops.usage.event.duplicates}. error.type 빈 값 = 성공.
 */
public class ModelUsageEventListener {

    static final String PROCESS_DURATION = "messaging.process.duration";
    static final String DUPLICATES = "aiops.usage.event.duplicates";
    static final String INVALID_REQUEST = "INVALID_REQUEST";
    static final String RESERVATION_NOT_FOUND = "RESERVATION_NOT_FOUND";
    static final String INTERNAL_ERROR = "INTERNAL_ERROR";

    private static final Logger log = LoggerFactory.getLogger(ModelUsageEventListener.class);

    private final ModelUsageService modelUsageService;
    private final String queueName;
    private final ModelUsageRecordedMessage message =
            new ModelUsageRecordedMessage(JsonMapper.builder().build());
    private final Map<String, Timer> processDurations;
    private final Counter duplicates;

    public ModelUsageEventListener(ModelUsageService modelUsageService, String queueName, MeterRegistry registry) {
        this.modelUsageService = Objects.requireNonNull(modelUsageService, "modelUsageService must not be null");
        this.queueName = Objects.requireNonNull(queueName, "queueName must not be null");
        this.processDurations = Map.of(
                "",
                processDuration(registry, queueName, ""),
                INVALID_REQUEST,
                processDuration(registry, queueName, INVALID_REQUEST),
                RESERVATION_NOT_FOUND,
                processDuration(registry, queueName, RESERVATION_NOT_FOUND),
                INTERNAL_ERROR,
                processDuration(registry, queueName, INTERNAL_ERROR));
        this.duplicates = Counter.builder(DUPLICATES)
                .description("event_id 중복으로 변경 없이 확인(ack)한 메시지 수")
                .tag("messaging.system.name", "aws.sqs")
                .tag("messaging.destination.name", queueName)
                .register(registry);
    }

    /**
     * 메시지 1건 처리. 예외 미전파.
     *
     * @param messageId SQS 메시지 ID (로그 연결)
     * @param receiveCount SQS {@code ApproximateReceiveCount}. 미제공 시 0
     */
    public MessageDisposition onMessage(String messageId, String body, int receiveCount) {
        long started = System.nanoTime();
        String errorType = "";
        try {
            ModelUsageRecorded event = message.parse(body);
            if (modelUsageService.recordModelUsage(event) == UsageRecordingResult.DUPLICATE_IGNORED) {
                duplicates.increment();
            }
            return MessageDisposition.ACKNOWLEDGE;
        } catch (InvalidModelUsageMessageException | ModelUsageMismatchException e) {
            errorType = INVALID_REQUEST;
            logRetained(messageId, receiveCount, errorType, e);
            return MessageDisposition.RETAIN;
        } catch (QuotaReservationNotFoundException e) {
            errorType = RESERVATION_NOT_FOUND;
            logRetained(messageId, receiveCount, errorType, e);
            return MessageDisposition.RETAIN;
        } catch (RuntimeException e) {
            errorType = INTERNAL_ERROR;
            logRetained(messageId, receiveCount, errorType, e);
            return MessageDisposition.RETAIN;
        } finally {
            processDurations.get(errorType).record(Duration.ofNanos(System.nanoTime() - started));
        }
    }

    private void logRetained(String messageId, int receiveCount, String errorType, RuntimeException e) {
        log.atWarn()
                .setMessage("model usage event not acknowledged: message_id={} receive_count={} error_code={} ({})")
                .addArgument(messageId)
                .addArgument(receiveCount)
                .addArgument(errorType)
                .addArgument(e.toString())
                .addKeyValue("event", "model_usage_event_retained")
                .addKeyValue("messaging.message.id", messageId)
                .addKeyValue("messaging.destination.name", queueName)
                .addKeyValue("receive_count", receiveCount)
                .addKeyValue("error_code", errorType)
                .addKeyValue("exception", e.toString())
                .log();
    }

    private static Timer processDuration(MeterRegistry registry, String queueName, String errorType) {
        return Timer.builder(PROCESS_DURATION)
                .description("SQS 메시지 1건 처리 시간. error.type 빈 값 = 성공(중복 포함)")
                .tag("messaging.system.name", "aws.sqs")
                .tag("messaging.operation.name", "process")
                .tag("messaging.destination.name", queueName)
                .tag("error.type", errorType)
                .register(registry);
    }
}
